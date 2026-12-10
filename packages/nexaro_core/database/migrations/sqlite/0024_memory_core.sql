-- NEXARO MEMORY M1: recuerdos explícitos, personales o asociados a un proyecto propio.
-- No se activa captura automática ni se copia el historial de conversaciones.
CREATE TABLE memory_items (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    memory_type TEXT NOT NULL CHECK (memory_type IN ('episodic', 'semantic', 'procedural', 'contextual')),
    content TEXT NOT NULL CHECK (length(trim(content)) BETWEEN 1 AND 8000),
    source_conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    confidence REAL NOT NULL DEFAULT 1.0 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    expires_at INTEGER CHECK (expires_at IS NULL OR expires_at > 0),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_memory_items_user_status_created
    ON memory_items(user_id, status, created_at DESC);
CREATE INDEX idx_memory_items_project_status_created
    ON memory_items(project_id, status, created_at DESC);

-- El ámbito de proyecto y la procedencia deben pertenecer al mismo usuario.
CREATE TRIGGER memory_items_owner_insert BEFORE INSERT ON memory_items
WHEN NEW.user_id <> OLD.user_id OR (NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.user_id
    )) OR (NEW.source_conversation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM conversations WHERE id = NEW.source_conversation_id AND user_id = NEW.user_id AND organization_id IS NULL
    ))
BEGIN
    SELECT RAISE(ABORT, 'memory_items: proyecto o conversación de otro propietario');
END;

CREATE TRIGGER memory_items_owner_update BEFORE UPDATE OF user_id, project_id, source_conversation_id
ON memory_items
WHEN (NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.user_id
    )) OR (NEW.source_conversation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM conversations WHERE id = NEW.source_conversation_id AND user_id = NEW.user_id
    ))
BEGIN
    SELECT RAISE(ABORT, 'memory_items: proyecto o conversación de otro propietario');
END;
