import { promises as fs } from "node:fs";
import path from "node:path";

export type ObservatoryRecord = Record<string, unknown>;

export type GxeObservatorySummary = {
  totalRecords: number;
  decisions: Record<string, number>;
  statuses: Record<string, number>;
  riskBands: Record<string, number>;
  averageRiskScore: number | null;
  latestActivityAt: string | null;
};

export type GxeObservatorySnapshot = {
  generatedAt: string;
  summary: GxeObservatorySummary;
  sources: Array<{
    name: string;
    file: string;
    records: number;
    available: boolean;
  }>;
  recent: ObservatoryRecord[];
};

const DATA_FILES = [
  "gxe_execution_receipts.jsonl",
  "gxe_simulation_receipts.jsonl",
  "gxe_execution_ledger.jsonl",
  "gxe_approvals.jsonl",
  "gxe_overrides.jsonl",
] as const;

function asString(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function nested(record: ObservatoryRecord, ...keys: string[]): unknown {
  let current: unknown = record;
  for (const key of keys) {
    if (!current || typeof current !== "object" || Array.isArray(current)) {
      return undefined;
    }
    current = (current as Record<string, unknown>)[key];
  }
  return current;
}

function firstString(record: ObservatoryRecord, paths: string[][]): string | null {
  for (const keys of paths) {
    const value = asString(nested(record, ...keys));
    if (value) return value;
  }
  return null;
}

function firstNumber(record: ObservatoryRecord, paths: string[][]): number | null {
  for (const keys of paths) {
    const value = asNumber(nested(record, ...keys));
    if (value !== null) return value;
  }
  return null;
}

function increment(bucket: Record<string, number>, key: string | null): void {
  if (!key) return;
  const normalized = key.toUpperCase();
  bucket[normalized] = (bucket[normalized] ?? 0) + 1;
}

export function summarizeGxeRecords(
  records: ObservatoryRecord[],
): GxeObservatorySummary {
  const decisions: Record<string, number> = {};
  const statuses: Record<string, number> = {};
  const riskBands: Record<string, number> = {};
  const riskScores: number[] = [];
  const timestamps: string[] = [];

  for (const record of records) {
    increment(
      decisions,
      firstString(record, [
        ["decision", "decision"],
        ["decision"],
        ["outcome"],
        ["result", "decision"],
      ]),
    );

    increment(
      statuses,
      firstString(record, [
        ["result", "status"],
        ["status"],
        ["executionStatus"],
      ]),
    );

    increment(
      riskBands,
      firstString(record, [
        ["risk", "band"],
        ["riskBand"],
        ["risk", "level"],
        ["level"],
      ]),
    );

    const riskScore = firstNumber(record, [
      ["risk", "score"],
      ["riskScore"],
      ["score"],
    ]);
    if (riskScore !== null) riskScores.push(riskScore);

    const timestamp = firstString(record, [
      ["createdAt"],
      ["evaluatedAt"],
      ["completedAt"],
      ["requestedAt"],
      ["timestamp"],
    ]);
    if (timestamp) timestamps.push(timestamp);
  }

  timestamps.sort((a, b) => Date.parse(b) - Date.parse(a));

  return {
    totalRecords: records.length,
    decisions,
    statuses,
    riskBands,
    averageRiskScore:
      riskScores.length > 0
        ? Number(
            (
              riskScores.reduce((sum, value) => sum + value, 0) /
              riskScores.length
            ).toFixed(2),
          )
        : null,
    latestActivityAt: timestamps[0] ?? null,
  };
}

async function readJsonl(filePath: string): Promise<ObservatoryRecord[]> {
  try {
    const content = await fs.readFile(filePath, "utf8");
    return content
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .flatMap((line) => {
        try {
          const parsed: unknown = JSON.parse(line);
          return parsed && typeof parsed === "object" && !Array.isArray(parsed)
            ? [parsed as ObservatoryRecord]
            : [];
        } catch {
          return [];
        }
      });
  } catch (error) {
    const code =
      error && typeof error === "object" && "code" in error
        ? String((error as { code?: unknown }).code)
        : "";
    if (code === "ENOENT") return [];
    throw error;
  }
}

export async function getGxeObservatorySnapshot(): Promise<GxeObservatorySnapshot> {
  const dataDirectory = path.join(process.cwd(), "data");
  const sourceResults = await Promise.all(
    DATA_FILES.map(async (file) => {
      const filePath = path.join(dataDirectory, file);
      const records = await readJsonl(filePath);
      return {
        file,
        records,
      };
    }),
  );

  const allRecords = sourceResults.flatMap(({ records }) => records);

  const recent = [...allRecords]
    .sort((a, b) => {
      const aTime =
        firstString(a, [["createdAt"], ["evaluatedAt"], ["timestamp"]]) ?? "";
      const bTime =
        firstString(b, [["createdAt"], ["evaluatedAt"], ["timestamp"]]) ?? "";
      return Date.parse(bTime) - Date.parse(aTime);
    })
    .slice(0, 12);

  return {
    generatedAt: new Date().toISOString(),
    summary: summarizeGxeRecords(allRecords),
    sources: sourceResults.map(({ file, records }) => ({
      name: file.replace(/^gxe_/, "").replace(/\.jsonl$/, ""),
      file,
      records: records.length,
      available: true,
    })),
    recent,
  };
}
