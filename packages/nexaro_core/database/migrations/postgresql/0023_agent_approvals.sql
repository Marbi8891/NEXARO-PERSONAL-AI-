-- Aprobaciones del runtime de agentes (APEX M2). Par de sqlite/0023_agent_approvals.sql.
CREATE TABLE agent_approvals (
    id uuid PRIMARY KEY,
    requester_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    tool text NOT NULL CHECK (length(tool) BETWEEN 1 AND 64),
    operation text NOT NULL CHECK (length(operation) BETWEEN 1 AND 64),
    params jsonb NOT NULL CHECK (length(params::text) <= 16384),
    digest text NOT NULL CHECK (length(digest) = 64),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'used', 'expired')),
    created_at bigint NOT NULL,
    expires_at bigint NOT NULL CHECK (expires_at > created_at),
    decided_at bigint,
    decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
    used_at bigint,
    -- Pendiente: sin decidir. Aprobada, rechazada o usada: decidida. Caducada: cualquiera.
    CHECK (status <> 'pending' OR decided_at IS NULL),
    CHECK (status NOT IN ('approved', 'rejected', 'used') OR decided_at IS NOT NULL),
    CHECK ((status = 'used') = (used_at IS NOT NULL))
);
CREATE INDEX idx_agent_approvals_requester ON agent_approvals(requester_user_id, status);
CREATE INDEX idx_agent_approvals_project ON agent_approvals(project_id);

-- Las mismas garantías que los triggers de SQLite: proyecto propio y operación inmutable.
CREATE FUNCTION agent_approvals_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT EXISTS (SELECT 1 FROM projects
                       WHERE id = NEW.project_id AND owner_user_id = NEW.requester_user_id) THEN
            RAISE EXCEPTION 'agent_approvals: el proyecto debe ser del solicitante';
        END IF;
    ELSIF (NEW.requester_user_id, NEW.project_id, NEW.tool, NEW.operation, NEW.params::text,
           NEW.digest, NEW.created_at, NEW.expires_at)
          IS DISTINCT FROM
          (OLD.requester_user_id, OLD.project_id, OLD.tool, OLD.operation, OLD.params::text,
           OLD.digest, OLD.created_at, OLD.expires_at) THEN
        RAISE EXCEPTION 'agent_approvals: la operación aprobada no se puede modificar';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER agent_approvals_guard BEFORE INSERT OR UPDATE ON agent_approvals
FOR EACH ROW EXECUTE FUNCTION agent_approvals_guard();
