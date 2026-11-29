-- Almacenamiento común de archivos (ADR-0030). Ver postgresql/0017_files.sql.
-- `file_blobs` guarda cada contenido UNA vez (clave: SHA-256); `files` son las entradas de cada
-- usuario que apuntan a él. Dos usuarios que suben el mismo archivo comparten el contenido, nunca
-- la entrada: cada uno solo ve las suyas. El contenido vive en la base de datos para que las copias
-- de seguridad, las transacciones y PostgreSQL lo cubran sin pasos aparte.
CREATE TABLE file_blobs (
    sha256 TEXT PRIMARY KEY CHECK (length(sha256) = 64),
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    data BLOB NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE files (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    mime_type TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('data', 'document')),
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    sha256 TEXT NOT NULL REFERENCES file_blobs(sha256),
    source TEXT NOT NULL DEFAULT 'files' CHECK (source IN
        ('files', 'chat', 'writing', 'datalab', 'knowledge', 'research', 'agents', 'workspace')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_files_owner ON files(owner_user_id, updated_at);
CREATE INDEX idx_files_project ON files(project_id);
CREATE INDEX idx_files_sha ON files(sha256);

-- Conocimiento puede recordar de qué archivo sale un documento (copia del texto, ADR-0030).
ALTER TABLE documents ADD COLUMN file_id TEXT REFERENCES files(id) ON DELETE SET NULL;

-- Un archivo solo pertenece a un proyecto del mismo propietario.
CREATE TRIGGER files_project_owner_insert BEFORE INSERT ON files
WHEN NEW.project_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
)
BEGIN
    SELECT RAISE(ABORT, 'files.project_id debe ser un proyecto del mismo propietario');
END;

CREATE TRIGGER files_project_owner_update BEFORE UPDATE OF project_id ON files
WHEN NEW.project_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
)
BEGIN
    SELECT RAISE(ABORT, 'files.project_id debe ser un proyecto del mismo propietario');
END;
