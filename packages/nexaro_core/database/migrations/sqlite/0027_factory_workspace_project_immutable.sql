-- Impide reasignar un workspace de proyecto o desvincularlo manualmente.
-- La única transición permitida a NULL es la acción FK ON DELETE SET NULL.
CREATE TRIGGER factory_workspace_project_immutable
BEFORE UPDATE OF project_id ON factory_workspaces
WHEN NEW.project_id IS NOT OLD.project_id
    AND NOT (
        NEW.project_id IS NULL
        AND OLD.project_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM projects WHERE id = OLD.project_id)
    )
BEGIN
    SELECT RAISE(ABORT, 'factory_workspaces: project_id es inmutable salvo al borrar el proyecto');
END;
