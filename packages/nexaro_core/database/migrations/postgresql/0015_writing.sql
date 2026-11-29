-- Writing (ADR-0028). Mismas columnas y reglas que sqlite/0015_writing.sql.
CREATE TABLE writing_documents (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
    kind text NOT NULL DEFAULT 'document' CHECK (kind IN
        ('document', 'email', 'report', 'article', 'cv', 'cover_letter', 'proposal')),
    content text NOT NULL DEFAULT '' CHECK (length(content) <= 200000),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_writing_documents_owner ON writing_documents(owner_user_id, updated_at);

CREATE TABLE writing_versions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES writing_documents(id) ON DELETE CASCADE,
    version integer NOT NULL,
    title text NOT NULL,
    content text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, version)
);

-- Un documento solo pertenece a un proyecto del mismo propietario.
CREATE FUNCTION writing_project_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
    ) THEN
        RAISE EXCEPTION 'writing_documents.project_id debe ser un proyecto del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER writing_project_owner
    BEFORE INSERT OR UPDATE OF project_id ON writing_documents
    FOR EACH ROW EXECUTE FUNCTION writing_project_owner();
