CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL,
  email_verified BOOLEAN,
  verification_token TEXT,
  terms_accepted_at TIMESTAMPTZ,
  bio TEXT,
  location TEXT,
  role TEXT,
  pms_member_id TEXT,
  pms_workspace TEXT,
  connected_to JSONB NOT NULL DEFAULT '[]'::jsonb,
  avatar TEXT,
  website TEXT,
  followers JSONB NOT NULL DEFAULT '[]'::jsonb,
  following JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE TABLE IF NOT EXISTS posts (
  id TEXT PRIMARY KEY,
  author_id TEXT,
  author_name TEXT NOT NULL,
  author_email TEXT NOT NULL,
  text TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL,
  likes JSONB NOT NULL DEFAULT '[]'::jsonb,
  comments JSONB NOT NULL DEFAULT '[]'::jsonb,
  media_url TEXT,
  media_type TEXT,
  constitutional_receipt_id TEXT,
  constitutional_decision TEXT,
  constitutional_hash TEXT,
  constitutional_runtime_version TEXT,
  kge_reasoning_trace_id TEXT,
  kge_trace_hash TEXT,
  kge_claim_id TEXT,
  kge_reasoning_decision TEXT,
  kge_reasoning_score DOUBLE PRECISION,
  kge_reasoning_explanation TEXT,
  kge_reasoning_summary TEXT,
  kge_concepts JSONB NOT NULL DEFAULT '[]'::jsonb,
  kge_node_count INTEGER,
  kge_relation_count INTEGER,
  kge_evidence_count INTEGER
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_posts_created_at ON posts(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_author_id ON posts(author_id);
