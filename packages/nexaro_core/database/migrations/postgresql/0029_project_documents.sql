-- NEXARO Workspaces, fase 3 (ADR-0059). Mismas columnas y reglas que
-- sqlite/0027_project_documents.sql.
ALTER TABLE documents ADD COLUMN project_id uuid REFERENCES projects(id) ON DELETE SET NULL;
CREATE INDEX idx_documents_project ON documents(project_id) WHERE project_id IS NOT NULL;

CREATE FUNCTION documents_project_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.project_id IS NULL THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.project_id IS DISTINCT FROM OLD.project_id THEN
        RAISE EXCEPTION 'documents.project_id no se puede cambiar';
    END IF;
    IF TG_OP = 'INSERT' AND NOT EXISTS (
        SELECT 1 FROM projects
        WHERE id = NEW.project_id
          AND owner_user_id = NEW.created_by
          AND document_organization_id = NEW.organization_id
    ) THEN
        RAISE EXCEPTION 'documents.project_id: proyecto propio con esta organización de documentos';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER documents_project_guard
    BEFORE INSERT OR UPDATE ON documents
    FOR EACH ROW EXECUTE FUNCTION documents_project_guard();
