-- Aprobaciones del runtime de agentes (APEX M2). Ver postgresql/0023_agent_approvals.sql y
-- docs/security/AGENT_APPROVALS.md. El cliente solo puede PEDIR una aprobación; la decide una
-- persona con sesión y la consume el servidor una sola vez, antes de caducar y solo si la
-- operación es exactamente la aprobada (digest SHA-256 de su forma canónica).
CREATE TABLE agent_approvals (
    id TEXT PRIMARY KEY,
    requester_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    tool TEXT NOT NULL CHECK (length(tool) BETWEEN 1 AND 64),
    operation TEXT NOT NULL CHECK (length(operation) BETWEEN 1 AND 64),
    params TEXT NOT NULL CHECK (length(params) <= 16384),
    digest TEXT NOT NULL CHECK (length(digest) = 64),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'used', 'expired')),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK (expires_at > created_at),
    decided_at INTEGER,
    decided_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    used_at INTEGER,
    -- Pendiente: sin decidir. Aprobada, rechazada o usada: decidida. Caducada: cualquiera.
    CHECK (status <> 'pending' OR decided_at IS NULL),
    CHECK (status NOT IN ('approved', 'rejected', 'used') OR decided_at IS NOT NULL),
    CHECK ((status = 'used') = (used_at IS NOT NULL))
);
CREATE INDEX idx_agent_approvals_requester ON agent_approvals(requester_user_id, status);
CREATE INDEX idx_agent_approvals_project ON agent_approvals(project_id);

-- Solo se piden aprobaciones sobre proyectos propios.
CREATE TRIGGER agent_approvals_project_owner BEFORE INSERT ON agent_approvals
WHEN NOT EXISTS (
    SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.requester_user_id)
BEGIN
    SELECT RAISE(ABORT, 'agent_approvals: el proyecto debe ser del solicitante');
END;

-- La operación aprobada no se puede cambiar después: ni herramienta, ni parámetros, ni digest.
CREATE TRIGGER agent_approvals_immutable BEFORE UPDATE OF
    requester_user_id, project_id, tool, operation, params, digest, created_at, expires_at
ON agent_approvals
BEGIN
    SELECT RAISE(ABORT, 'agent_approvals: la operación aprobada no se puede modificar');
END;
