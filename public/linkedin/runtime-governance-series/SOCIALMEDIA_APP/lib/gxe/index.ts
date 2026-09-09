import { createHash, randomUUID } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";

export type GxeMode = "SIMULATION" | "PRODUCTION";
export type GxeDecision = "GO" | "STOP" | "HOLD" | "ESCALATE";
export type GxeStatus = "DECIDED" | "EXECUTED" | "DENIED" | "HELD" | "ESCALATED" | "FAILED";

export type ExecutionRequest = {
  requestId: string;
  mode: GxeMode;
  action: { type: string; target: string; parameters?: Record<string, unknown> };
  context: {
    actorId: string;
    actorRoles: string[];
    authorityScopes: string[];
    environment: string;
    constitutionalReceiptId?: string;
    kgeTraceId?: string;
    metadata?: Record<string, unknown>;
  };
  requestedAt: string;
};

export type ExecutionReceipt = {
  receiptId: string;
  request: ExecutionRequest;
  decision: {
    decision: GxeDecision;
    reasons: Array<{ code: string; message: string; severity: "INFO" | "WARNING" | "CRITICAL" }>;
    evaluatedAt: string;
    policyVersion: string;
  };
  result: {
    executed: boolean;
    status: GxeStatus;
    output?: Record<string, unknown>;
    error?: string;
    startedAt?: string;
    completedAt?: string;
  };
  createdAt: string;
  previousReceiptHash: string | null;
  receiptHash: string;
};

export function canonicalize(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(canonicalize).join(",")}]`;
  const object = value as Record<string, unknown>;
  return `{${Object.keys(object).sort().map((key) => `${JSON.stringify(key)}:${canonicalize(object[key])}`).join(",")}}`;
}

export function sha256(value: unknown): string {
  return createHash("sha256").update(canonicalize(value)).digest("hex");
}

const HIGH_IMPACT = new Set(["PAYMENT", "TRANSFER_FUNDS", "DELETE_RESOURCE", "PUBLISH_PUBLIC", "EXPORT_CONTROLLED_DATA", "DEPLOY_PRODUCTION"]);
const handlers = new Map<string, (request: ExecutionRequest) => Promise<Record<string, unknown>>>();
const DATA_DIR = process.env.GXE_DATA_DIRECTORY ?? path.join(process.cwd(), "data");
const RECEIPTS = path.join(DATA_DIR, "gxe_execution_receipts.jsonl");
const LEDGER = path.join(DATA_DIR, "gxe_execution_ledger.jsonl");

export function registerExecutionHandler(actionType: string, handler: (request: ExecutionRequest) => Promise<Record<string, unknown>>): void {
  handlers.set(actionType.trim().toUpperCase(), handler);
}

async function ensureStore(): Promise<void> {
  await fs.mkdir(DATA_DIR, { recursive: true });
  for (const file of [RECEIPTS, LEDGER]) {
    try { await fs.access(file); } catch { await fs.writeFile(file, "", "utf8"); }
  }
}

async function readLines<T>(file: string): Promise<T[]> {
  await ensureStore();
  return (await fs.readFile(file, "utf8")).split("\n").filter(Boolean).map((line) => JSON.parse(line) as T);
}

export async function listExecutionReceipts(): Promise<ExecutionReceipt[]> {
  return readLines<ExecutionReceipt>(RECEIPTS);
}

export async function findExecutionReceipt(receiptId: string): Promise<ExecutionReceipt | null> {
  return (await listExecutionReceipts()).find((receipt) => receipt.receiptId === receiptId) ?? null;
}

export function verifyReceiptHash(receipt: ExecutionReceipt): boolean {
  const { receiptHash, ...material } = receipt;
  return receiptHash === sha256(material);
}

export function evaluateCorePolicy(request: ExecutionRequest) {
  const reasons: ExecutionReceipt["decision"]["reasons"] = [];
  const type = request.action.type.trim().toUpperCase();
  if (!request.context.actorId.trim()) reasons.push({ code: "ACTOR_REQUIRED", message: "Execution requires an identified actor.", severity: "CRITICAL" });
  if (!type) reasons.push({ code: "ACTION_REQUIRED", message: "Execution action type is missing.", severity: "CRITICAL" });
  if (!request.action.target.trim()) reasons.push({ code: "TARGET_REQUIRED", message: "Execution target is missing.", severity: "CRITICAL" });
  if (request.context.metadata?.revoked === true) reasons.push({ code: "AUTHORITY_REVOKED", message: "Actor authority has been revoked.", severity: "CRITICAL" });
  if (request.mode === "PRODUCTION" && HIGH_IMPACT.has(type) && !request.context.authorityScopes.includes(`execute:${type}`)) reasons.push({ code: "AUTHORITY_SCOPE_MISSING", message: `Missing required authority scope execute:${type}.`, severity: "CRITICAL" });
  if (request.mode === "PRODUCTION" && HIGH_IMPACT.has(type) && !request.context.constitutionalReceiptId) reasons.push({ code: "CONSTITUTIONAL_RECEIPT_REQUIRED", message: "High-impact production execution requires a constitutional receipt.", severity: "CRITICAL" });
  if (request.mode === "PRODUCTION" && HIGH_IMPACT.has(type) && !request.context.kgeTraceId) reasons.push({ code: "REASONING_TRACE_REQUIRED", message: "High-impact production execution requires a persisted KGE trace.", severity: "WARNING" });
  const decision: GxeDecision = reasons.some((r) => r.severity === "CRITICAL") ? "STOP" : reasons.some((r) => r.severity === "WARNING") ? "HOLD" : "GO";
  if (!reasons.length) reasons.push({ code: request.mode === "SIMULATION" ? "SIMULATION_ADMISSIBLE" : "CORE_POLICY_ADMISSIBLE", message: request.mode === "SIMULATION" ? "Admissible for simulation; no external action will execute." : "The request satisfies GXE Core policy.", severity: "INFO" });
  return { decision, reasons };
}

async function persist(receiptBase: Omit<ExecutionReceipt, "previousReceiptHash" | "receiptHash">): Promise<ExecutionReceipt> {
  const existing = await listExecutionReceipts();
  const previousReceiptHash = existing.at(-1)?.receiptHash ?? null;
  const material = { ...receiptBase, previousReceiptHash };
  const receipt: ExecutionReceipt = { ...material, receiptHash: sha256(material) };
  await fs.appendFile(RECEIPTS, `${canonicalize(receipt)}\n`, "utf8");

  const ledger = await readLines<Record<string, unknown>>(LEDGER);
  const previousEntryHash = (ledger.at(-1)?.entryHash as string | undefined) ?? null;
  const entryMaterial = { sequence: ledger.length + 1, receiptId: receipt.receiptId, requestId: receipt.request.requestId, decision: receipt.decision.decision, status: receipt.result.status, recordedAt: receipt.createdAt, previousEntryHash };
  await fs.appendFile(LEDGER, `${canonicalize({ ...entryMaterial, entryHash: sha256(entryMaterial) })}\n`, "utf8");
  return receipt;
}

export async function submitExecutionRequest(input: { requestId?: string; mode?: GxeMode; action: ExecutionRequest["action"]; context: ExecutionRequest["context"] }): Promise<ExecutionReceipt> {
  const now = new Date().toISOString();
  const request: ExecutionRequest = { requestId: input.requestId ?? `gxe-request-${randomUUID()}`, mode: input.mode ?? "SIMULATION", action: input.action, context: input.context, requestedAt: now };
  const outcome = evaluateCorePolicy(request);
  let result: ExecutionReceipt["result"];

  if (request.mode === "SIMULATION") {
    result = { executed: false, status: outcome.decision === "STOP" ? "DENIED" : outcome.decision === "HOLD" ? "HELD" : "DECIDED", output: { simulated: true, actionType: request.action.type, target: request.action.target }, startedAt: now, completedAt: now };
  } else if (outcome.decision === "STOP") result = { executed: false, status: "DENIED", completedAt: now };
  else if (outcome.decision === "HOLD") result = { executed: false, status: "HELD", completedAt: now };
  else {
    const handler = handlers.get(request.action.type.trim().toUpperCase());
    if (!handler) result = { executed: false, status: "HELD", error: "No external execution handler is registered.", startedAt: now, completedAt: new Date().toISOString() };
    else {
      try { result = { executed: true, status: "EXECUTED", output: await handler(request), startedAt: now, completedAt: new Date().toISOString() }; }
      catch (error) { result = { executed: false, status: "FAILED", error: error instanceof Error ? error.message : "Unknown execution error.", startedAt: now, completedAt: new Date().toISOString() }; }
    }
  }

  return persist({ receiptId: `gxe-receipt-${randomUUID()}`, request, decision: { decision: outcome.decision, reasons: outcome.reasons, evaluatedAt: new Date().toISOString(), policyVersion: "gxe-core-1.0.0" }, result, createdAt: new Date().toISOString() });
}

export async function getRuntimeSummary() {
  const receipts = await listExecutionReceipts();
  return {
    total: receipts.length,
    go: receipts.filter((r) => r.decision.decision === "GO").length,
    stop: receipts.filter((r) => r.decision.decision === "STOP").length,
    hold: receipts.filter((r) => r.decision.decision === "HOLD").length,
    simulations: receipts.filter((r) => r.request.mode === "SIMULATION").length,
    production: receipts.filter((r) => r.request.mode === "PRODUCTION").length,
    integrityValid: receipts.every(verifyReceiptHash),
    latestReceiptId: receipts.at(-1)?.receiptId ?? null,
  };
}
export * from "./canonical";
export * from "./types";
export * from "./governance";
export * from "./risk";
export * from "./observatory";
export * from "./telemetry";
export * from "./telemetry-bridge";
