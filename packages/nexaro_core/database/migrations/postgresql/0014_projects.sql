-- Proyectos personales (ADR-0027). Mismas columnas y reglas que sqlite/0014_projects.sql.
CREATE TABLE projects (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 500),
    instructions text NOT NULL DEFAULT '' CHECK (length(instructions) <= 8000),
    document_organization_id uuid REFERENCES organizations(id) ON DELETE SET NULL,
    agent text,
    model text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_user_id, name)
);
CREATE INDEX idx_projects_owner ON projects(owner_user_id);

ALTER TABLE conversations ADD COLUMN project_id uuid REFERENCES projects(id) ON DELETE SET NULL;
CREATE INDEX idx_conversations_project ON conversations(project_id);

-- Una conversación solo entra en un proyecto de su mismo propietario.
CREATE FUNCTION conversations_project_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.user_id
    ) THEN
        RAISE EXCEPTION 'conversations.project_id debe ser un proyecto del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER conversations_project_owner
    BEFORE INSERT OR UPDATE OF project_id ON conversations
    FOR EACH ROW EXECUTE FUNCTION conversations_project_owner();
