-- Journal persistente de operaciones de agentes (Agent Runtime, ADR-0044).
CREATE TABLE agent_operations (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tool text NOT NULL,
    parameters_json jsonb NOT NULL,
    status text NOT NULL CHECK(status IN
        ('PLANNED','RUNNING','SUCCEEDED','FAILED','BLOCKED','VERIFIED')),
    exit_code integer,
    result_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL,
    started_at timestamptz,
    finished_at timestamptz
);
CREATE INDEX idx_agent_operations_owner_created
    ON agent_operations(owner_user_id, created_at DESC);
CREATE UNIQUE INDEX idx_agent_operations_one_running_per_owner
    ON agent_operations(owner_user_id) WHERE status='RUNNING';
