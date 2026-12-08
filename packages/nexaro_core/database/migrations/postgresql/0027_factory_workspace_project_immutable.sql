-- Impide reasignar un workspace de proyecto o desvincularlo manualmente.
-- La acción FK ON DELETE SET NULL se ejecuta tras borrar la fila referenciada.
CREATE OR REPLACE FUNCTION guard_factory_workspace_project_immutable()
RETURNS trigger AS $workspace_project_immutable$
BEGIN
    IF NEW.project_id IS DISTINCT FROM OLD.project_id
        AND NOT (
            NEW.project_id IS NULL
            AND OLD.project_id IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM projects WHERE id = OLD.project_id)
        ) THEN
        RAISE EXCEPTION 'factory_workspaces: project_id es inmutable salvo al borrar el proyecto';
    END IF;
    RETURN NEW;
END;
$workspace_project_immutable$ LANGUAGE plpgsql;

CREATE TRIGGER factory_workspace_project_immutable
BEFORE UPDATE OF project_id ON factory_workspaces
FOR EACH ROW EXECUTE FUNCTION guard_factory_workspace_project_immutable();
