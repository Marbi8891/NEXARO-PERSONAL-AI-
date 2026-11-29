-- Almacenamiento común de archivos (ADR-0030). Mismas columnas y reglas que sqlite/0017_files.sql.
CREATE TABLE file_blobs (
    sha256 text PRIMARY KEY CHECK (length(sha256) = 64),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    data bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE files (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    mime_type text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('data', 'document')),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    sha256 text NOT NULL REFERENCES file_blobs(sha256),
    source text NOT NULL DEFAULT 'files' CHECK (source IN
        ('files', 'chat', 'writing', 'datalab', 'knowledge', 'research', 'agents', 'workspace')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_files_owner ON files(owner_user_id, updated_at);
CREATE INDEX idx_files_project ON files(project_id);
CREATE INDEX idx_files_sha ON files(sha256);

ALTER TABLE documents ADD COLUMN file_id uuid REFERENCES files(id) ON DELETE SET NULL;

-- Un archivo solo pertenece a un proyecto del mismo propietario.
CREATE FUNCTION files_project_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
    ) THEN
        RAISE EXCEPTION 'files.project_id debe ser un proyecto del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER files_project_owner
    BEFORE INSERT OR UPDATE OF project_id ON files
    FOR EACH ROW EXECUTE FUNCTION files_project_owner();
