-- Motor de ejecuciones (Enterprise M4, ADR-EAP-002 opción A). Par de postgresql/0027.
-- Número provisional: se renumera al fusionar (docs/enterprise/MIGRATION_TRIAGE.md).
--
-- 1. Reconstruye `agent_runs` SIN perder filas: siete estados del contrato `TaskStatus`, agentes
--    integrados (`builtin_agent`) además de los de organización, idempotencia, plazos y versión del
--    agente usada. Mapeo: queued→pending, succeeded→completed, canceled→cancelled.
-- 2. Crea `agent_run_steps` (pasos con arrendamiento) y `agent_messages` (solo anexado).
--
-- `tasks` es la única tabla que apunta a `agent_runs`. Con las claves foráneas activas (dentro de la
-- transacción no se pueden desactivar), borrar `agent_runs` con tareas que la referencian fallaría, y
-- aplazar la comprobación no basta: SQLite cuenta la violación del DROP y el RENAME no la descuenta.
-- Por eso: se copia `tasks`, se borra (borrar una tabla hija no viola nada), se reconstruye
-- `agent_runs` y se vuelve a crear `tasks` con su definición idéntica (0002) y las mismas filas.
CREATE TABLE tasks_m4_copy AS SELECT * FROM tasks;
DROP TABLE tasks;

CREATE TABLE agent_runs_m4 (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_id TEXT,
    agent_version INTEGER CHECK (agent_version IS NULL OR agent_version >= 1),
    builtin_agent TEXT CHECK (builtin_agent IS NULL OR length(builtin_agent) BETWEEN 1 AND 64),
    parent_run_id TEXT,
    triggered_by TEXT REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
        ('pending', 'running', 'waiting', 'completed', 'failed', 'blocked', 'cancelled')),
    error_kind TEXT CHECK (error_kind IS NULL OR length(error_kind) <= 64),
    goal_digest TEXT CHECK (goal_digest IS NULL OR length(goal_digest) = 64),
    idempotency_key TEXT CHECK (idempotency_key IS NULL OR length(idempotency_key) BETWEEN 1 AND 128),
    autonomy_level INTEGER NOT NULL DEFAULT 2 CHECK (autonomy_level BETWEEN 1 AND 4),
    limits_json TEXT NOT NULL DEFAULT '{}',
    deadline_at INTEGER,
    request_id TEXT CHECK (request_id IS NULL OR length(request_id) <= 64),
    started_at TIMESTAMP,
    finished_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP,
    -- Exactamente uno: agente de organización o agente integrado.
    CHECK ((agent_id IS NULL) <> (builtin_agent IS NULL)),
    UNIQUE (id, organization_id),
    UNIQUE (organization_id, idempotency_key),
    FOREIGN KEY (agent_id, organization_id)
        REFERENCES agents(id, organization_id) ON DELETE CASCADE,
    FOREIGN KEY (parent_run_id, organization_id)
        REFERENCES agent_runs(id, organization_id) ON DELETE CASCADE
);

INSERT INTO agent_runs_m4 (id, organization_id, agent_id, agent_version, triggered_by, status,
                           error_kind, started_at, finished_at, created_at, updated_at)
SELECT r.id, r.organization_id, r.agent_id, a.current_version, r.triggered_by,
       CASE r.status WHEN 'queued' THEN 'pending' WHEN 'succeeded' THEN 'completed'
                     WHEN 'canceled' THEN 'cancelled' ELSE r.status END,
       r.error_kind, r.started_at, r.finished_at, r.created_at, r.created_at
FROM agent_runs r LEFT JOIN agents a ON a.id = r.agent_id AND a.organization_id = r.organization_id;

DROP TABLE agent_runs;
ALTER TABLE agent_runs_m4 RENAME TO agent_runs;
CREATE INDEX idx_agent_runs_org ON agent_runs(organization_id, agent_id, created_at);
CREATE INDEX idx_agent_runs_status ON agent_runs(status, deadline_at);
CREATE INDEX idx_agent_runs_parent ON agent_runs(parent_run_id);

-- `tasks` vuelve exactamente como en 0002, con sus filas.
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    agent_run_id TEXT,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'done', 'canceled')),
    due_at TIMESTAMP,
    assignee_user_id TEXT REFERENCES users(id),
    created_by TEXT REFERENCES users(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (id, organization_id),
    FOREIGN KEY (agent_run_id, organization_id) REFERENCES agent_runs(id, organization_id)
);
CREATE INDEX idx_tasks_org ON tasks(organization_id, status);
INSERT INTO tasks (id, organization_id, agent_run_id, title, status, due_at, assignee_user_id,
                   created_by, created_at)
SELECT id, organization_id, agent_run_id, title, status, due_at, assignee_user_id, created_by,
       created_at
FROM tasks_m4_copy;
DROP TABLE tasks_m4_copy;

-- Un paso es la unidad que se reclama, se reintenta o se bloquea. No guarda contenido: la entrada
-- y la salida son mensajes (`input_message_id`, `output_message_id`); aquí solo su digest.
CREATE TABLE agent_run_steps (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL CHECK (seq >= 1),
    kind TEXT NOT NULL CHECK (length(kind) BETWEEN 1 AND 64),
    side_effects INTEGER NOT NULL CHECK (side_effects IN (0, 1)),
    idempotent INTEGER NOT NULL CHECK (idempotent IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
        ('pending', 'running', 'waiting', 'completed', 'failed', 'blocked', 'cancelled')),
    attempt INTEGER NOT NULL DEFAULT 1 CHECK (attempt >= 1),
    max_attempts INTEGER NOT NULL CHECK (max_attempts BETWEEN 1 AND 10),
    lease_owner TEXT,
    lease_expires_at INTEGER,
    input_message_id TEXT,
    output_message_id TEXT,
    result_digest TEXT CHECK (result_digest IS NULL OR length(result_digest) = 64),
    error_kind TEXT CHECK (error_kind IS NULL OR length(error_kind) <= 64),
    started_at INTEGER,
    finished_at INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    -- Arrendamiento solo mientras corre.
    CHECK ((status = 'running') = (lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)),
    UNIQUE (run_id, seq),
    FOREIGN KEY (run_id, organization_id)
        REFERENCES agent_runs(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_agent_run_steps_claim ON agent_run_steps(status, organization_id, created_at);
CREATE INDEX idx_agent_run_steps_lease ON agent_run_steps(status, lease_expires_at);

-- Mensajes `AgentMessage v1`: el único canal entre agentes. Solo anexado.
CREATE TABLE agent_messages (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    step_id TEXT,
    sender TEXT NOT NULL CHECK (length(sender) BETWEEN 1 AND 64),
    recipient TEXT NOT NULL CHECK (length(recipient) BETWEEN 1 AND 64),
    kind TEXT NOT NULL CHECK (kind IN ('task', 'result', 'review', 'escalation', 'cancel')),
    payload TEXT NOT NULL CHECK (length(payload) <= 32768),
    created_at TEXT NOT NULL,
    CHECK (sender <> recipient),
    FOREIGN KEY (run_id, organization_id)
        REFERENCES agent_runs(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_agent_messages_run ON agent_messages(run_id, created_at);

CREATE TRIGGER agent_messages_no_update BEFORE UPDATE ON agent_messages
BEGIN
    SELECT RAISE(ABORT, 'agent_messages: solo anexado');
END;
-- Borrar la ejecución borra sus mensajes (cascada); borrar uno suelto, no.
CREATE TRIGGER agent_messages_no_delete BEFORE DELETE ON agent_messages
WHEN EXISTS (SELECT 1 FROM agent_runs WHERE id = OLD.run_id)
BEGIN
    SELECT RAISE(ABORT, 'agent_messages: solo anexado');
END;
