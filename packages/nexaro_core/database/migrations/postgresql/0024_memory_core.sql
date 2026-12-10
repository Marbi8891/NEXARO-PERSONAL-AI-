-- NEXARO MEMORY M1: par de sqlite/0024_memory_core.sql.
CREATE TABLE memory_items (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
    memory_type text NOT NULL CHECK (memory_type IN ('episodic', 'semantic', 'procedural', 'contextual')),
    content text NOT NULL CHECK (length(btrim(content)) BETWEEN 1 AND 8000),
    source_conversation_id uuid REFERENCES conversations(id) ON DELETE SET NULL,
    confidence double precision NOT NULL DEFAULT 1.0 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    expires_at bigint CHECK (expires_at IS NULL OR expires_at > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_memory_items_user_status_created
    ON memory_items(user_id, status, created_at DESC);
CREATE INDEX idx_memory_items_project_status_created
    ON memory_items(project_id, status, created_at DESC);

CREATE FUNCTION memory_items_owner_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.user_id IS DISTINCT FROM OLD.user_id THEN
        RAISE EXCEPTION 'memory_items: el propietario no se puede cambiar';
    END IF;
    IF NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.user_id
    ) THEN
        RAISE EXCEPTION 'memory_items: proyecto de otro propietario';
    END IF;
    IF NEW.source_conversation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM conversations WHERE id = NEW.source_conversation_id AND user_id = NEW.user_id AND organization_id IS NULL
    ) THEN
        RAISE EXCEPTION 'memory_items: conversación de otro propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER memory_items_owner_guard BEFORE INSERT OR UPDATE OF
    user_id, project_id, source_conversation_id ON memory_items
    FOR EACH ROW EXECUTE FUNCTION memory_items_owner_guard();
