import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { appendTelemetryEvent, type GxeTelemetryEvent } from "./telemetry";

type JsonRecord = Record<string, unknown>;

export type BridgeSourceResult = {
  file: string;
  scanned: number;
  emitted: number;
  skipped: number;
  malformed: number;
};

export type RuntimeTelemetryBridgeResult = {
  startedAt: string;
  completedAt: string;
  scannedFiles: number;
  scannedRecords: number;
  emittedEvents: number;
  skippedRecords: number;
  malformedRecords: number;
  sources: BridgeSourceResult[];
};

const SOURCE_FILES = [
  "gxe_execution_receipts.jsonl",
  "gxe_simulation_receipts.jsonl",
  "gxe_execution_ledger.jsonl",
  "gxe_approvals.jsonl",
  "gxe_overrides.jsonl",
  "gxe_policies.jsonl",
  "gxe_authorities.jsonl",
  "gxe_delegations.jsonl",
  "constitutional_receipts.jsonl",
  "constitutional_execution_receipts.jsonl",
  "decision_receipts.jsonl",
] as const;

const TELEMETRY_FILE = "gxe_telemetry_events.jsonl";
const STATE_FILE = "gxe_telemetry_bridge_state.json";

function isRecord(value: unknown): value is JsonRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function nested(record: JsonRecord, ...keys: string[]): unknown {
  let current: unknown = record;
  for (const key of keys) {
    if (!isRecord(current)) return undefined;
    current = current[key];
  }
  return current;
}

function firstString(record: JsonRecord, paths: string[][]): string | undefined {
  for (const keys of paths) {
    const value = nested(record, ...keys);
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return undefined;
}

function firstNumber(record: JsonRecord, paths: string[][]): number | undefined {
  for (const keys of paths) {
    const value = nested(record, ...keys);
    if (typeof value === "number" && Number.isFinite(value)) return value;
  }
  return undefined;
}

function normaliseDecision(value: string | undefined): string | undefined {
  if (!value) return undefined;
  const decision = value.toUpperCase();
  if (decision === "GO" || decision === "ADMIT") return "ALLOW";
  if (decision === "STOP" || decision === "REJECT") return "DENY";
  return decision;
}

function canonicalise(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(canonicalise).join(",")}]`;
  const object = value as Record<string, unknown>;
  return `{${Object.keys(object).sort().map((key) => `${JSON.stringify(key)}:${canonicalise(object[key])}`).join(",")}}`;
}

function fingerprint(sourceFile: string, record: JsonRecord): string {
  return createHash("sha256").update(`${sourceFile}:${canonicalise(record)}`).digest("hex");
}

function eventTypeFor(sourceFile: string, record: JsonRecord, decision: string | undefined): string {
  const explicit = firstString(record, [["eventType"], ["type"], ["kind"]]);
  if (explicit?.includes("_")) return explicit.toUpperCase();
  if (sourceFile.includes("simulation")) return "SIMULATION_COMPLETED";
  if (sourceFile.includes("approval")) return "APPROVAL_RECORDED";
  if (sourceFile.includes("override")) return "OVERRIDE_RECORDED";
  if (sourceFile.includes("delegation")) return "AUTHORITY_DELEGATED";
  if (sourceFile.includes("authorit")) return "AUTHORITY_EVALUATED";
  if (sourceFile.includes("polic")) return "POLICY_EVALUATED";
  if (sourceFile.includes("receipt")) return "RECEIPT_WRITTEN";
  if (decision === "ALLOW") return "EXECUTION_ADMITTED";
  if (decision === "DENY") return "EXECUTION_STOPPED";
  if (decision === "HOLD" || decision === "ESCALATE") return "EXECUTION_HELD";
  return "RUNTIME_RECORD_OBSERVED";
}

function mapRecordToTelemetry(sourceFile: string, record: JsonRecord): Omit<GxeTelemetryEvent, "occurredAt"> & { occurredAt?: string } {
  const decision = normaliseDecision(firstString(record, [["decision", "decision"], ["decision"], ["outcome"], ["result", "decision"]]));
  return {
    eventId: `gxe_bridge_${fingerprint(sourceFile, record).slice(0, 32)}`,
    eventType: eventTypeFor(sourceFile, record, decision),
    occurredAt: firstString(record, [["occurredAt"], ["createdAt"], ["evaluatedAt"], ["completedAt"], ["requestedAt"], ["timestamp"]]) ?? new Date().toISOString(),
    source: `runtime-bridge:${sourceFile}`,
    decision,
    status: firstString(record, [["result", "status"], ["status"], ["executionStatus"], ["verification", "status"]]),
    riskScore: firstNumber(record, [["risk", "score"], ["riskScore"], ["score"]]),
    receiptId: firstString(record, [["receiptId"], ["receipt", "receiptId"], ["id"]]),
    payload: { bridged: true, sourceFile, original: record },
  };
}

async function readState(statePath: string): Promise<Set<string>> {
  try {
    const parsed = JSON.parse(await fs.readFile(statePath, "utf8")) as { fingerprints?: string[] };
    return new Set(Array.isArray(parsed.fingerprints) ? parsed.fingerprints : []);
  } catch {
    return new Set();
  }
}

async function writeState(statePath: string, fingerprints: Set<string>): Promise<void> {
  const temporary = `${statePath}.tmp`;
  await fs.writeFile(temporary, `${JSON.stringify({ version: 1, updatedAt: new Date().toISOString(), fingerprints: [...fingerprints].sort() }, null, 2)}\n`, "utf8");
  await fs.rename(temporary, statePath);
}

async function readJsonLines(filePath: string): Promise<{ records: JsonRecord[]; malformed: number }> {
  try {
    const content = await fs.readFile(filePath, "utf8");
    let malformed = 0;
    const records = content.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).flatMap((line) => {
      try {
        const parsed: unknown = JSON.parse(line);
        if (isRecord(parsed)) return [parsed];
        malformed += 1;
        return [];
      } catch {
        malformed += 1;
        return [];
      }
    });
    return { records, malformed };
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return { records: [], malformed: 0 };
    throw error;
  }
}

async function discoverSources(dataDirectory: string): Promise<string[]> {
  const configured = new Set<string>(SOURCE_FILES);
  try {
    const entries = await fs.readdir(dataDirectory);
    for (const entry of entries) {
      if (entry.endsWith(".jsonl") && entry !== TELEMETRY_FILE && /(receipt|execution|decision|simulation|approval|override|policy|authority|delegation|ledger)/i.test(entry)) configured.add(entry);
    }
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  return [...configured].sort();
}

export async function syncRuntimeTelemetry(): Promise<RuntimeTelemetryBridgeResult> {
  const startedAt = new Date().toISOString();
  const dataDirectory = path.join(process.cwd(), "data");
  const statePath = path.join(dataDirectory, STATE_FILE);
  await fs.mkdir(dataDirectory, { recursive: true });

  const known = await readState(statePath);
  const sourceFiles = await discoverSources(dataDirectory);
  const sources: BridgeSourceResult[] = [];

  for (const file of sourceFiles) {
    const { records, malformed } = await readJsonLines(path.join(dataDirectory, file));
    let emitted = 0;
    let skipped = 0;
    for (const record of records) {
      const recordFingerprint = fingerprint(file, record);
      if (known.has(recordFingerprint)) {
        skipped += 1;
        continue;
      }
      await appendTelemetryEvent(mapRecordToTelemetry(file, record));
      known.add(recordFingerprint);
      emitted += 1;
    }
    sources.push({ file, scanned: records.length, emitted, skipped, malformed });
  }

  await writeState(statePath, known);
  return {
    startedAt,
    completedAt: new Date().toISOString(),
    scannedFiles: sources.length,
    scannedRecords: sources.reduce((sum, item) => sum + item.scanned, 0),
    emittedEvents: sources.reduce((sum, item) => sum + item.emitted, 0),
    skippedRecords: sources.reduce((sum, item) => sum + item.skipped, 0),
    malformedRecords: sources.reduce((sum, item) => sum + item.malformed, 0),
    sources,
  };
}
