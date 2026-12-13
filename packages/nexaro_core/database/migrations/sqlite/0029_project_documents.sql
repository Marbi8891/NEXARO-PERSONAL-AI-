-- NEXARO Workspaces, fase 3 (ADR-0059): documentos de un proyecto. Ver
-- postgresql/0027_project_documents.sql.
--
-- Un documento de proyecto es un documento de la organización del proyecto con `project_id`: las
-- reglas de la organización (pertenencia, documents:read/write, aislamiento) no cambian. El chat
-- de una conversación del proyecto busca solo en ellos. Borrar el proyecto los deja en la
-- organización sin proyecto (como sus conversaciones).
ALTER TABLE documents ADD COLUMN project_id TEXT REFERENCES projects(id) ON DELETE SET NULL;
CREATE INDEX idx_documents_project ON documents(project_id) WHERE project_id IS NOT NULL;

-- Solo el propietario del proyecto, en la organización de documentos del proyecto.
CREATE TRIGGER documents_project_insert BEFORE INSERT ON documents
WHEN NEW.project_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM projects
    WHERE id = NEW.project_id
      AND owner_user_id = NEW.created_by
      AND document_organization_id = NEW.organization_id
)
BEGIN
    SELECT RAISE(ABORT, 'documents.project_id: proyecto propio con esta organización de documentos');
END;

-- El proyecto de un documento no se cambia después (sí se vacía al borrar el proyecto): así los
-- índices en memoria, que se invalidan por altas y bajas de documentos, nunca quedan desfasados.
CREATE TRIGGER documents_project_update BEFORE UPDATE OF project_id ON documents
WHEN NEW.project_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'documents.project_id no se puede cambiar');
END;
