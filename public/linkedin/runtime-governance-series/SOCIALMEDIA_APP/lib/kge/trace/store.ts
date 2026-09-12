import { getPool } from "@/lib/db/client";
import { hashReasoningTrace } from "./hash";
import type {
  PersistedReasoningTrace,
  PersistReasoningTraceInput,
} from "./types";

type ReasoningTraceRow = {
  trace: PersistedReasoningTrace;
};

function rowToTrace(row: ReasoningTraceRow): PersistedReasoningTrace {
  return row.trace;
}

export async function readReasoningTraces(): Promise<PersistedReasoningTrace[]> {
  const result = await getPool().query<ReasoningTraceRow>(
    `SELECT trace
     FROM kge_reasoning_traces
     ORDER BY persisted_at DESC`,
  );

  return result.rows.map(rowToTrace);
}

export async function persistReasoningTrace(
  input: PersistReasoningTraceInput,
): Promise<PersistedReasoningTrace> {
  const persistedAt = new Date().toISOString();
  const unhashed = { ...input, persistedAt };

  const traceHash = hashReasoningTrace(
    unhashed as unknown as Record<string, unknown>,
  );

  const trace: PersistedReasoningTrace = {
    ...unhashed,
    traceHash,
  };

  const inserted = await getPool().query<ReasoningTraceRow>(
    `INSERT INTO kge_reasoning_traces (
       trace_id,
       post_id,
       constitutional_receipt_id,
       trace_hash,
       trace,
       persisted_at
     )
     VALUES ($1, $2, $3, $4, $5::jsonb, $6)
     ON CONFLICT (trace_id) DO NOTHING
     RETURNING trace`,
    [
      trace.traceId,
      trace.postId,
      trace.constitutionalReceiptId,
      trace.traceHash,
      JSON.stringify(trace),
      trace.persistedAt,
    ],
  );

  if (inserted.rowCount) {
    return rowToTrace(inserted.rows[0]);
  }

  const existing = await getPool().query<ReasoningTraceRow & {
    trace_hash: string;
  }>(
    `SELECT trace, trace_hash
     FROM kge_reasoning_traces
     WHERE trace_id = $1
     LIMIT 1`,
    [trace.traceId],
  );

  if (!existing.rowCount) {
    throw new Error(
      `KGE reasoning trace persistence failed for trace ${trace.traceId}`,
    );
  }

  if (existing.rows[0].trace_hash !== trace.traceHash) {
    throw new Error(
      `KGE reasoning trace collision detected for trace ${trace.traceId}`,
    );
  }

  return rowToTrace(existing.rows[0]);
}

export async function findReasoningTraceById(
  traceId: string,
): Promise<PersistedReasoningTrace | null> {
  const result = await getPool().query<ReasoningTraceRow>(
    `SELECT trace
     FROM kge_reasoning_traces
     WHERE trace_id = $1
     LIMIT 1`,
    [traceId],
  );

  return result.rowCount ? rowToTrace(result.rows[0]) : null;
}

export async function findReasoningTraceByPostId(
  postId: string,
): Promise<PersistedReasoningTrace | null> {
  const result = await getPool().query<ReasoningTraceRow>(
    `SELECT trace
     FROM kge_reasoning_traces
     WHERE post_id = $1
     ORDER BY persisted_at DESC
     LIMIT 1`,
    [postId],
  );

  return result.rowCount ? rowToTrace(result.rows[0]) : null;
}

export function verifyReasoningTraceHash(
  trace: PersistedReasoningTrace,
): boolean {
  const { traceHash, ...unhashed } = trace;

  return (
    hashReasoningTrace(unhashed as unknown as Record<string, unknown>) ===
    traceHash
  );
}
