-- Motor de ejecuciones (Enterprise M4, ADR-EAP-002 opción A). Par de sqlite/0027.
-- Número provisional: se renumera al fusionar (docs/enterprise/MIGRATION_TRIAGE.md).
-- En PostgreSQL no hace falta reconstruir: se cambia el CHECK y se añaden columnas.
ALTER TABLE agent_runs DROP CONSTRAINT IF EXISTS agent_runs_status_check;
UPDATE agent_runs SET status = CASE status WHEN 'queued' THEN 'pending'
    WHEN 'succeeded' THEN 'completed' WHEN 'canceled' THEN 'cancelled' ELSE status END;
ALTER TABLE agent_runs ALTER COLUMN status SET DEFAULT 'pending';
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_status_check CHECK (status IN
    ('pending', 'running', 'waiting', 'completed', 'failed', 'blocked', 'cancelled'));

ALTER TABLE agent_runs ALTER COLUMN agent_id DROP NOT NULL;
ALTER TABLE agent_runs ADD COLUMN agent_version integer
    CHECK (agent_version IS NULL OR agent_version >= 1);
ALTER TABLE agent_runs ADD COLUMN builtin_agent text
    CHECK (builtin_agent IS NULL OR length(builtin_agent) BETWEEN 1 AND 64);
ALTER TABLE agent_runs ADD COLUMN parent_run_id uuid;
ALTER TABLE agent_runs ADD COLUMN goal_digest text
    CHECK (goal_digest IS NULL OR length(goal_digest) = 64);
ALTER TABLE agent_runs ADD COLUMN idempotency_key text
    CHECK (idempotency_key IS NULL OR length(idempotency_key) BETWEEN 1 AND 128);
ALTER TABLE agent_runs ADD COLUMN autonomy_level integer NOT NULL DEFAULT 2
    CHECK (autonomy_level BETWEEN 1 AND 4);
ALTER TABLE agent_runs ADD COLUMN limits_json jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE agent_runs ADD COLUMN deadline_at bigint;
ALTER TABLE agent_runs ADD COLUMN request_id text
    CHECK (request_id IS NULL OR length(request_id) <= 64);
ALTER TABLE agent_runs ADD COLUMN updated_at timestamptz;
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_one_agent
    CHECK ((agent_id IS NULL) <> (builtin_agent IS NULL));
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_idempotency UNIQUE (organization_id, idempotency_key);
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_parent
    FOREIGN KEY (parent_run_id, organization_id)
    REFERENCES agent_runs(id, organization_id) ON DELETE CASCADE;
UPDATE agent_runs r SET agent_version = a.current_version, updated_at = r.created_at
FROM agents a WHERE a.id = r.agent_id AND a.organization_id = r.organization_id;
CREATE INDEX idx_agent_runs_status ON agent_runs(status, deadline_at);
CREATE INDEX idx_agent_runs_parent ON agent_runs(parent_run_id);

CREATE TABLE agent_run_steps (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL,
    run_id uuid NOT NULL,
    seq integer NOT NULL CHECK (seq >= 1),
    kind text NOT NULL CHECK (length(kind) BETWEEN 1 AND 64),
    side_effects boolean NOT NULL,
    idempotent boolean NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN
        ('pending', 'running', 'waiting', 'completed', 'failed', 'blocked', 'cancelled')),
    attempt integer NOT NULL DEFAULT 1 CHECK (attempt >= 1),
    max_attempts integer NOT NULL CHECK (max_attempts BETWEEN 1 AND 10),
    lease_owner text,
    lease_expires_at bigint,
    input_message_id uuid,
    output_message_id uuid,
    result_digest text CHECK (result_digest IS NULL OR length(result_digest) = 64),
    error_kind text CHECK (error_kind IS NULL OR length(error_kind) <= 64),
    started_at bigint,
    finished_at bigint,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'running') = (lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)),
    UNIQUE (run_id, seq),
    FOREIGN KEY (run_id, organization_id)
        REFERENCES agent_runs(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_agent_run_steps_claim ON agent_run_steps(status, organization_id, created_at);
CREATE INDEX idx_agent_run_steps_lease ON agent_run_steps(status, lease_expires_at);

CREATE TABLE agent_messages (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL,
    run_id uuid NOT NULL,
    step_id uuid,
    sender text NOT NULL CHECK (length(sender) BETWEEN 1 AND 64),
    recipient text NOT NULL CHECK (length(recipient) BETWEEN 1 AND 64),
    kind text NOT NULL CHECK (kind IN ('task', 'result', 'review', 'escalation', 'cancel')),
    payload jsonb NOT NULL CHECK (length(payload::text) <= 32768),
    created_at text NOT NULL,
    CHECK (sender <> recipient),
    FOREIGN KEY (run_id, organization_id)
        REFERENCES agent_runs(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_agent_messages_run ON agent_messages(run_id, created_at);

-- Solo anexado. El borrado en cascada de la ejecución sí se permite (la fila padre ya no existe).
CREATE FUNCTION agent_messages_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM agent_runs WHERE id = OLD.run_id) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'agent_messages: solo anexado';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER agent_messages_append_only BEFORE UPDATE OR DELETE ON agent_messages
FOR EACH ROW EXECUTE FUNCTION agent_messages_append_only();

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['agent_run_steps', 'agent_messages'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING (organization_id = nullif(current_setting(''nexaro.organization_id'', true), '''')::uuid)
                 WITH CHECK (organization_id = nullif(current_setting(''nexaro.organization_id'', true), '''')::uuid)',
            t);
    END LOOP;
END $$;
