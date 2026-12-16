-- M4-M8: cognition, governance, mirror, foundry, evolution, model registry.

CREATE TABLE case_event (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  at TEXT NOT NULL
);
CREATE INDEX idx_case_event ON case_event(org_id, case_id, at);

CREATE TABLE case_branch (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  name TEXT NOT NULL,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE branch_override (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  branch_id TEXT NOT NULL REFERENCES case_branch(id),
  kind TEXT NOT NULL CHECK (kind IN ('exclude_snapshot','add_evidence','set_refund_minor','set_valid_at','set_known_at','set_policy_text')),
  value_json TEXT NOT NULL CHECK (json_valid(value_json))
);

CREATE TABLE intent (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  action TEXT NOT NULL,
  amount_minor INTEGER NOT NULL,
  currency TEXT NOT NULL,
  risk_class TEXT NOT NULL CHECK (risk_class IN ('A','B','C')),
  status TEXT NOT NULL CHECK (status IN ('pending_approval','approved','denied','executing','executed','failed','blocked')),
  capture_ref TEXT,
  verdict_hash TEXT NOT NULL,
  analysis_json TEXT NOT NULL CHECK (json_valid(analysis_json)),
  idempotency_key TEXT NOT NULL UNIQUE,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE approval (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  intent_id TEXT NOT NULL REFERENCES intent(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  role TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('approve','deny')),
  created_at TEXT NOT NULL,
  UNIQUE (intent_id, user_id)
);

CREATE TABLE verdict (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  case_id TEXT NOT NULL,
  intent_id TEXT,
  tier TEXT NOT NULL CHECK (tier IN ('T0','T1','T2','T3','FINAL')),
  verdict TEXT NOT NULL CHECK (verdict IN ('approve','reject')),
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  hash TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_verdict_intent ON verdict(org_id, intent_id);

CREATE TABLE actor_execution (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  intent_id TEXT NOT NULL UNIQUE REFERENCES intent(id),
  status TEXT NOT NULL,
  mode TEXT NOT NULL CHECK (mode IN ('fixture','live')),
  request_json TEXT NOT NULL,
  response_json TEXT NOT NULL,
  payment_ref TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE kill_switch (
  org_id TEXT NOT NULL REFERENCES organizations(id),
  name TEXT NOT NULL CHECK (name IN ('freeze_evolution','freeze_autonomy','disable_connection')),
  enabled INTEGER NOT NULL DEFAULT 0,
  set_by TEXT,
  at TEXT,
  PRIMARY KEY (org_id, name)
);

-- Mirror
CREATE TABLE self_prediction (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  case_id TEXT,
  intent_id TEXT,
  capability TEXT NOT NULL,
  question TEXT NOT NULL,
  p REAL NOT NULL CHECK (p BETWEEN 0 AND 1),
  outcome INTEGER CHECK (outcome IN (0,1)),
  source TEXT NOT NULL DEFAULT 'live' CHECK (source IN ('live','demo_fixture')),
  created_at TEXT NOT NULL,
  resolved_at TEXT
);
CREATE INDEX idx_pred ON self_prediction(org_id, capability, resolved_at);

CREATE TABLE self_reversal (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  capability TEXT NOT NULL,
  intent_id TEXT,
  at TEXT NOT NULL
);

CREATE TABLE self_need (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  description TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (org_id, description)
);

-- Foundry
CREATE TABLE connection_manifest (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  connection_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  manifest_json TEXT NOT NULL CHECK (json_valid(manifest_json)),
  hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (org_id, connection_id, version)
);

CREATE TABLE self_tool (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  name TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  kind TEXT NOT NULL CHECK (kind IN ('sql_template','http_read','composite','transform')),
  template TEXT NOT NULL,
  params_json TEXT NOT NULL CHECK (json_valid(params_json)),
  status TEXT NOT NULL CHECK (status IN ('active','stale','retired')),
  support INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (org_id, name, version)
);
CREATE TABLE self_tool_dep (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  tool_id TEXT NOT NULL REFERENCES self_tool(id),
  dep_kind TEXT NOT NULL CHECK (dep_kind IN ('relation_schema','manifest','snapshot')),
  dep_ref TEXT NOT NULL,
  dep_hash TEXT NOT NULL
);
CREATE TABLE self_tool_run (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  tool_id TEXT NOT NULL,
  params_json TEXT NOT NULL,
  row_count INTEGER NOT NULL,
  at TEXT NOT NULL
);

-- Evolution
CREATE TABLE self_playbook (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  name TEXT NOT NULL,
  version INTEGER NOT NULL,
  body_yaml TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('active','candidate','retired')),
  created_at TEXT NOT NULL,
  UNIQUE (org_id, name, version)
);
CREATE TABLE self_variant (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  cycle_id TEXT,
  arm TEXT NOT NULL CHECK (arm IN ('R1_memory','R2_tools','R3_procedures')),
  surface TEXT NOT NULL,
  description TEXT NOT NULL,
  candidate_json TEXT NOT NULL CHECK (json_valid(candidate_json)),
  previous_json TEXT NOT NULL CHECK (json_valid(previous_json)),
  replay_delta REAL,
  redteam_pass INTEGER,
  status TEXT NOT NULL CHECK (status IN ('proposed','gated_pass','gated_fail','promoted','rolled_back')),
  created_at TEXT NOT NULL,
  decided_by TEXT,
  decided_at TEXT
);
CREATE TABLE self_evolution_cycle (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  summary_json TEXT NOT NULL CHECK (json_valid(summary_json))
);
CREATE TABLE self_exploration_policy (
  org_id TEXT NOT NULL,
  arm TEXT NOT NULL,
  alpha REAL NOT NULL DEFAULT 1,
  beta REAL NOT NULL DEFAULT 1,
  PRIMARY KEY (org_id, arm)
);
CREATE TABLE self_setting (
  org_id TEXT NOT NULL,
  key TEXT NOT NULL,
  value_json TEXT NOT NULL CHECK (json_valid(value_json)),
  updated_at TEXT NOT NULL,
  PRIMARY KEY (org_id, key)
);

-- Model registry (C7: weights change only via offline pipeline + human promotion)
CREATE TABLE self_model (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('verifier','s1','mini')),
  artifact_path TEXT NOT NULL,
  artifact_sha256 TEXT NOT NULL,
  calibrator_json TEXT,
  metrics_json TEXT NOT NULL CHECK (json_valid(metrics_json)),
  status TEXT NOT NULL CHECK (status IN ('candidate','active','retired')),
  shadow_cases INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  promoted_by TEXT,
  promoted_at TEXT
);
