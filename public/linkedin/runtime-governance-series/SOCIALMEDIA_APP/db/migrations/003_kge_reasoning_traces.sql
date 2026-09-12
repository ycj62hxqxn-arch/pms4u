CREATE TABLE IF NOT EXISTS kge_reasoning_traces (
  trace_id TEXT PRIMARY KEY,
  post_id TEXT NOT NULL,
  constitutional_receipt_id TEXT NOT NULL,
  trace_hash TEXT NOT NULL,
  trace JSONB NOT NULL,
  persisted_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kge_reasoning_traces_post_id
  ON kge_reasoning_traces (post_id);

CREATE INDEX IF NOT EXISTS idx_kge_reasoning_traces_constitutional_receipt_id
  ON kge_reasoning_traces (constitutional_receipt_id);

CREATE INDEX IF NOT EXISTS idx_kge_reasoning_traces_persisted_at
  ON kge_reasoning_traces (persisted_at DESC);
