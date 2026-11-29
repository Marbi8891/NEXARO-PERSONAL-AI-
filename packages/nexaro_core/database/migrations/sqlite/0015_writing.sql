-- Writing (ADR-0028). Ver postgresql/0015_writing.sql.
-- Documentos de escritura personales: solo su propietario los ve. Pueden pertenecer a un proyecto
-- propio (ADR-0027). Cada guardado con cambios crea una versión; se conservan las últimas 50.
CREATE TABLE writing_documents (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
    kind TEXT NOT NULL DEFAULT 'document' CHECK (kind IN
        ('document', 'email', 'report', 'article', 'cv', 'cover_letter', 'proposal')),
    content TEXT NOT NULL DEFAULT '' CHECK (length(content) <= 200000),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_writing_documents_owner ON writing_documents(owner_user_id, updated_at);

CREATE TABLE writing_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES writing_documents(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (document_id, version)
);

-- Un documento solo pertenece a un proyecto del mismo propietario.
CREATE TRIGGER writing_project_owner_insert BEFORE INSERT ON writing_documents
WHEN NEW.project_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
)
BEGIN
    SELECT RAISE(ABORT, 'writing_documents.project_id debe ser un proyecto del mismo propietario');
END;

CREATE TRIGGER writing_project_owner_update BEFORE UPDATE OF project_id ON writing_documents
WHEN NEW.project_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
)
BEGIN
    SELECT RAISE(ABORT, 'writing_documents.project_id debe ser un proyecto del mismo propietario');
END;
