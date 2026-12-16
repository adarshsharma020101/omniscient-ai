-- OmniScient AI schema v1 (SQLite 3). Milestones M1-M3 scope.
-- Timestamps: UTC ISO-8601 with microseconds (lexicographically ordered). Money: integer minor units.

-- ===================== Auth & tenancy =====================
CREATE TABLE organizations (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE users (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  name TEXT NOT NULL,
  created_at TEXT NOT NULL,
  disabled_at TEXT
);

CREATE TABLE memberships (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  role TEXT NOT NULL CHECK (role IN ('admin','lead','analyst','viewer','presenter','external_agent')),
  created_at TEXT NOT NULL,
  UNIQUE (org_id, user_id)
);

CREATE TABLE local_credentials (
  user_id TEXT PRIMARY KEY REFERENCES users(id),
  password_hash TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  refresh_jti_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_used_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  revoke_reason TEXT,
  user_agent TEXT,
  ip TEXT
);
CREATE INDEX idx_sessions_user ON sessions(org_id, user_id);

CREATE TABLE api_tokens (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  token_hash TEXT NOT NULL UNIQUE,
  label TEXT NOT NULL,
  created_at TEXT NOT NULL,
  revoked_at TEXT
);

CREATE TABLE channel_links (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  provider TEXT NOT NULL CHECK (provider IN ('telegram','slack')),
  external_user_id TEXT NOT NULL,
  external_team_id TEXT,
  chat_id TEXT,
  linked_at TEXT NOT NULL,
  revoked_at TEXT
);

CREATE TABLE link_challenges (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  provider TEXT NOT NULL,
  code_hash TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  consumed_at TEXT
);

CREATE TABLE auth_audit (
  id TEXT PRIMARY KEY,
  org_id TEXT,
  user_id TEXT,
  email TEXT,
  kind TEXT NOT NULL,
  ok INTEGER NOT NULL,
  ip TEXT,
  at TEXT NOT NULL
);
CREATE INDEX idx_auth_audit_email ON auth_audit(email, kind, at);

-- ===================== Hash-chained audit log (C9) =====================
CREATE TABLE audit_event (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  id TEXT NOT NULL UNIQUE,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL,
  actor_type TEXT NOT NULL,
  actor_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  at TEXT NOT NULL
);
CREATE INDEX idx_audit_org ON audit_event(org_id, seq);

-- ===================== Job queue (replaces SKIP LOCKED) =====================
CREATE TABLE job_queue (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','leased','done','failed')),
  available_at TEXT NOT NULL,
  lease_owner TEXT,
  leased_until TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 5,
  dedupe_key TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_error TEXT
);
CREATE UNIQUE INDEX idx_job_dedupe ON job_queue(org_id, dedupe_key) WHERE dedupe_key IS NOT NULL;
CREATE INDEX idx_job_claim ON job_queue(status, available_at, created_at);

-- ===================== World memory (bitemporal) =====================
CREATE TABLE world_connection (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'fixture' CHECK (mode IN ('fixture','live')),
  disabled_at TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (org_id, id)
);

CREATE TABLE world_snapshot (
  sha256 TEXT NOT NULL,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  connection_id TEXT NOT NULL,
  entity TEXT NOT NULL,
  source_key TEXT NOT NULL,
  source_url TEXT,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  retrieved_at TEXT NOT NULL,
  trust_tier INTEGER NOT NULL CHECK (trust_tier BETWEEN 0 AND 4),
  speaker_role TEXT,
  instruction_like INTEGER NOT NULL DEFAULT 0 CHECK (instruction_like IN (0,1)),
  PRIMARY KEY (org_id, sha256)
);

CREATE TABLE world_quarantine (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  snapshot_sha TEXT NOT NULL,
  reason TEXT NOT NULL,
  matched TEXT NOT NULL,
  created_at TEXT NOT NULL,
  reviewed_at TEXT,
  FOREIGN KEY (org_id, snapshot_sha) REFERENCES world_snapshot(org_id, sha256)
);

CREATE TABLE world_edge (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  src_entity TEXT NOT NULL,
  dst_entity TEXT NOT NULL,
  kind TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 1.0,
  snapshot_sha TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (org_id, src_entity, dst_entity, kind)
);

-- Typed bitemporal entity tables. Row visible at (V, K) iff
--   valid_from <= V < coalesce(valid_to, inf)  AND  tx_from <= K < coalesce(tx_to, inf)
CREATE TABLE world_payment (
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES organizations(id), entity_id TEXT NOT NULL,
  connection_id TEXT NOT NULL, source_key TEXT NOT NULL,
  party_id TEXT, amount_minor INTEGER, currency TEXT, status TEXT, refunded_minor INTEGER NOT NULL DEFAULT 0,
  valid_from TEXT NOT NULL, valid_to TEXT, tx_from TEXT NOT NULL, tx_to TEXT,
  snapshot_sha TEXT NOT NULL, trust_tier INTEGER NOT NULL,
  FOREIGN KEY (org_id, snapshot_sha) REFERENCES world_snapshot(org_id, sha256)
);
CREATE INDEX idx_wpay ON world_payment(org_id, entity_id, tx_to, valid_to);

CREATE TABLE world_dispute (
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES organizations(id), entity_id TEXT NOT NULL,
  connection_id TEXT NOT NULL, source_key TEXT NOT NULL,
  payment_id TEXT, reason TEXT, status TEXT, deadline_at TEXT, amount_minor INTEGER, currency TEXT,
  valid_from TEXT NOT NULL, valid_to TEXT, tx_from TEXT NOT NULL, tx_to TEXT,
  snapshot_sha TEXT NOT NULL, trust_tier INTEGER NOT NULL,
  FOREIGN KEY (org_id, snapshot_sha) REFERENCES world_snapshot(org_id, sha256)
);
CREATE INDEX idx_wdis ON world_dispute(org_id, entity_id, tx_to, valid_to);

CREATE TABLE world_policy (
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES organizations(id), entity_id TEXT NOT NULL,
  connection_id TEXT NOT NULL, source_key TEXT NOT NULL,
  title TEXT, body TEXT, version_hash TEXT, auto_approve_cap_minor INTEGER,
  valid_from TEXT NOT NULL, valid_to TEXT, tx_from TEXT NOT NULL, tx_to TEXT,
  snapshot_sha TEXT NOT NULL, trust_tier INTEGER NOT NULL,
  FOREIGN KEY (org_id, snapshot_sha) REFERENCES world_snapshot(org_id, sha256)
);
CREATE INDEX idx_wpol ON world_policy(org_id, entity_id, tx_to, valid_to);

CREATE TABLE world_ticket (
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES organizations(id), entity_id TEXT NOT NULL,
  connection_id TEXT NOT NULL, source_key TEXT NOT NULL,
  party_id TEXT, subject TEXT, body TEXT, status TEXT,
  valid_from TEXT NOT NULL, valid_to TEXT, tx_from TEXT NOT NULL, tx_to TEXT,
  snapshot_sha TEXT NOT NULL, trust_tier INTEGER NOT NULL,
  FOREIGN KEY (org_id, snapshot_sha) REFERENCES world_snapshot(org_id, sha256)
);
CREATE INDEX idx_wtix ON world_ticket(org_id, entity_id, tx_to, valid_to);

-- memory_sql views: full history + instruction_like inherited from the snapshot.
-- Time cutoffs are injected by the guard at query time, never baked into the view.
CREATE VIEW world_v_payment AS
  SELECT t.*, s.instruction_like AS instruction_like FROM world_payment t
  JOIN world_snapshot s ON s.org_id = t.org_id AND s.sha256 = t.snapshot_sha;
CREATE VIEW world_v_dispute AS
  SELECT t.*, s.instruction_like AS instruction_like FROM world_dispute t
  JOIN world_snapshot s ON s.org_id = t.org_id AND s.sha256 = t.snapshot_sha;
CREATE VIEW world_v_policy AS
  SELECT t.*, s.instruction_like AS instruction_like FROM world_policy t
  JOIN world_snapshot s ON s.org_id = t.org_id AND s.sha256 = t.snapshot_sha;
CREATE VIEW world_v_ticket AS
  SELECT t.*, s.instruction_like AS instruction_like FROM world_ticket t
  JOIN world_snapshot s ON s.org_id = t.org_id AND s.sha256 = t.snapshot_sha;

-- Free text (Slack, Telegram, Notion notes, tickets). Quarantined text is never indexed.
CREATE TABLE world_text_chunk (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  snapshot_sha TEXT NOT NULL,
  entity_id TEXT,
  text TEXT NOT NULL,
  trust_tier INTEGER NOT NULL,
  speaker_role TEXT,
  instruction_like INTEGER NOT NULL DEFAULT 0,
  valid_from TEXT NOT NULL,
  tx_from TEXT NOT NULL,
  FOREIGN KEY (org_id, snapshot_sha) REFERENCES world_snapshot(org_id, sha256)
);
CREATE VIRTUAL TABLE world_text_fts USING fts5(text, org_id UNINDEXED, chunk_id UNINDEXED);
CREATE TRIGGER trg_world_text_ai AFTER INSERT ON world_text_chunk WHEN new.instruction_like = 0 BEGIN
  INSERT INTO world_text_fts(text, org_id, chunk_id) VALUES (new.text, new.org_id, new.id);
END;

CREATE TABLE embedding (
  org_id TEXT NOT NULL,
  owner_kind TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  trust_tier INTEGER NOT NULL,
  valid_from TEXT NOT NULL,
  tx_from TEXT NOT NULL,
  dim INTEGER NOT NULL,
  vec BLOB NOT NULL,
  PRIMARY KEY (org_id, owner_kind, owner_id)
);

-- ===================== Experience memory =====================
CREATE TABLE cases (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  title TEXT NOT NULL,
  case_type TEXT NOT NULL,
  status TEXT NOT NULL,
  anchor_entity TEXT NOT NULL,
  amount_minor INTEGER NOT NULL,
  currency TEXT NOT NULL,
  valid_at TEXT NOT NULL,
  known_at TEXT NOT NULL,
  deadline_at TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE exp_episode (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  entity_id TEXT,
  case_type TEXT,
  summary TEXT NOT NULL,
  outcome TEXT,
  instruction_like INTEGER NOT NULL DEFAULT 0,
  valid_from TEXT NOT NULL, valid_to TEXT, tx_from TEXT NOT NULL, tx_to TEXT
);
CREATE VIRTUAL TABLE exp_episode_fts USING fts5(summary, org_id UNINDEXED, episode_id UNINDEXED);
CREATE TRIGGER trg_exp_episode_ai AFTER INSERT ON exp_episode WHEN new.instruction_like = 0 BEGIN
  INSERT INTO exp_episode_fts(summary, org_id, episode_id) VALUES (new.summary, new.org_id, new.id);
END;

CREATE TABLE decision_receipt (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  receipt_hash TEXT NOT NULL,
  blob_sha TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- ===================== Self memory (read-only seed in M3; calibration arrives in M7) =====================
CREATE TABLE self_gap (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  description TEXT NOT NULL,
  severity INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE self_capability (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  capability TEXT NOT NULL,
  n_resolved INTEGER NOT NULL DEFAULT 0,
  brier REAL,
  autonomy_level INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
