-- Proyectos personales (ADR-0027). Ver postgresql/0014_projects.sql.
-- Un proyecto agrupa conversaciones y aporta contexto: instrucciones (se añaden al prompt,
-- subordinadas a las reglas de la plataforma), una organización cuyos documentos se proponen
-- consultar (siempre opt-in en el chat) y un agente y un modelo preferidos. Solo su propietario
-- lo ve. Borrar un proyecto NO borra sus conversaciones: quedan sin proyecto.
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 500),
    instructions TEXT NOT NULL DEFAULT '' CHECK (length(instructions) <= 8000),
    document_organization_id TEXT REFERENCES organizations(id) ON DELETE SET NULL,
    agent TEXT,
    model TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (owner_user_id, name)
);
CREATE INDEX idx_projects_owner ON projects(owner_user_id);

ALTER TABLE conversations ADD COLUMN project_id TEXT REFERENCES projects(id) ON DELETE SET NULL;
CREATE INDEX idx_conversations_project ON conversations(project_id);

-- Una conversación solo entra en un proyecto de su mismo propietario.
CREATE TRIGGER conversations_project_owner_insert BEFORE INSERT ON conversations
WHEN NEW.project_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.user_id
)
BEGIN
    SELECT RAISE(ABORT, 'conversations.project_id debe ser un proyecto del mismo propietario');
END;

CREATE TRIGGER conversations_project_owner_update BEFORE UPDATE OF project_id ON conversations
WHEN NEW.project_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.user_id
)
BEGIN
    SELECT RAISE(ABORT, 'conversations.project_id debe ser un proyecto del mismo propietario');
END;
