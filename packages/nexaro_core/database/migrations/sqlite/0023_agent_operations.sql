-- Journal persistente de operaciones de agentes (Agent Runtime, ADR-0044).
CREATE TABLE agent_operations (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tool TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('PLANNED','RUNNING','SUCCEEDED','FAILED','BLOCKED','VERIFIED')),
    exit_code INTEGER,
    result_json TEXT NOT NULL DEFAULT '{}',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX idx_agent_operations_owner_created
    ON agent_operations(owner_user_id, created_at DESC);
CREATE UNIQUE INDEX idx_agent_operations_one_running_per_owner
    ON agent_operations(owner_user_id) WHERE status='RUNNING';
