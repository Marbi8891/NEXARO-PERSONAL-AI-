ALTER TABLE factory_workspaces ADD COLUMN relative_path_key TEXT NOT NULL DEFAULT '';
UPDATE factory_workspaces SET relative_path_key = lower(relative_path) WHERE relative_path_key = '';
CREATE INDEX idx_factory_workspaces_path_key ON factory_workspaces(relative_path_key);

CREATE TRIGGER factory_workspace_path_overlap_insert
BEFORE INSERT ON factory_workspaces
WHEN NEW.relative_path_key = ''
    OR NEW.relative_path_key <> lower(NEW.relative_path)
    OR EXISTS (
        SELECT 1 FROM factory_workspaces
        WHERE relative_path_key = NEW.relative_path_key
            OR substr(NEW.relative_path_key, 1, length(relative_path_key) + 1)
                = relative_path_key || '/'
            OR substr(relative_path_key, 1, length(NEW.relative_path_key) + 1)
                = NEW.relative_path_key || '/'
    )
BEGIN
    SELECT RAISE(ABORT, 'factory_workspaces: los workspaces no pueden solaparse');
END;

-- Inmutabilidad de PatchSets y transiciones supervisadas (ADR-0043).
CREATE TRIGGER factory_workspace_owner_update
BEFORE UPDATE OF owner_user_id, relative_path, relative_path_key, project_id ON factory_workspaces
WHEN NEW.owner_user_id IS NOT OLD.owner_user_id
    OR NEW.relative_path IS NOT OLD.relative_path
    OR NEW.relative_path_key IS NOT OLD.relative_path_key
    OR (
        NEW.project_id IS NOT NULL
        AND NOT EXISTS (
            SELECT 1 FROM projects
            WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
        )
    )
BEGIN
    SELECT RAISE(ABORT, 'factory_workspaces: owner, path o project no válido');
END;

CREATE TRIGGER factory_patch_set_pending_insert
BEFORE INSERT ON factory_patch_sets
WHEN NEW.status <> 'pending_approval'
    OR NEW.approved_hash IS NOT NULL
    OR NEW.approved_at IS NOT NULL
    OR NEW.applied_at IS NOT NULL
    OR NEW.failure_reason <> ''
BEGIN
    SELECT RAISE(ABORT, 'factory_patch_sets: la propuesta debe crearse pendiente');
END;

CREATE TRIGGER factory_patch_set_immutable
BEFORE UPDATE ON factory_patch_sets
WHEN OLD.id IS NOT NEW.id
    OR OLD.workspace_id IS NOT NEW.workspace_id
    OR OLD.owner_user_id IS NOT NEW.owner_user_id
    OR OLD.task_id IS NOT NEW.task_id
    OR OLD.summary IS NOT NEW.summary
    OR OLD.patch_json IS NOT NEW.patch_json
    OR OLD.patch_hash IS NOT NEW.patch_hash
    OR OLD.expires_at IS NOT NEW.expires_at
    OR OLD.created_at IS NOT NEW.created_at
    OR (
        OLD.approved_hash IS NULL
        AND NEW.approved_hash IS NOT NULL
        AND NOT (
            OLD.status = 'pending_approval'
            AND NEW.status = 'approved'
            AND NEW.approved_hash = NEW.patch_hash
        )
    )
    OR (
        OLD.approved_hash IS NOT NULL
        AND NEW.approved_hash IS NOT OLD.approved_hash
    )
    OR (
        OLD.approved_at IS NULL
        AND NEW.approved_at IS NOT NULL
        AND NOT (OLD.status = 'pending_approval' AND NEW.status = 'approved')
    )
    OR (
        OLD.approved_at IS NOT NULL
        AND NEW.approved_at IS NOT OLD.approved_at
    )
    OR (
        OLD.applied_at IS NULL
        AND NEW.applied_at IS NOT NULL
        AND NEW.status <> 'applied'
    )
    OR (
        OLD.applied_at IS NOT NULL
        AND NEW.applied_at IS NOT OLD.applied_at
    )
    OR (
        OLD.failure_reason <> ''
        AND NEW.failure_reason IS NOT OLD.failure_reason
    )
    OR (
        NEW.failure_reason <> ''
        AND NEW.status <> 'failed'
    )
    OR (
        NEW.status IN ('approved', 'applying', 'applied', 'conflict', 'failed')
        AND (NEW.approved_hash IS NOT NEW.patch_hash OR NEW.approved_at IS NULL)
    )
    OR (NEW.status = 'pending_approval' AND (
        NEW.approved_hash IS NOT NULL OR NEW.approved_at IS NOT NULL
    ))
    OR (NEW.status = 'applied' AND NEW.applied_at IS NULL)
    OR (NEW.status <> 'applied' AND NEW.applied_at IS NOT NULL)
    OR (NEW.status = 'failed' AND NEW.failure_reason = '')
    OR (NEW.status <> 'failed' AND NEW.failure_reason <> '')
    OR NOT (
        OLD.status = NEW.status
        OR (OLD.status = 'pending_approval' AND NEW.status IN ('approved', 'rejected', 'expired'))
        OR (OLD.status = 'approved' AND NEW.status IN ('applying', 'conflict', 'expired'))
        OR (OLD.status = 'applying' AND NEW.status IN ('applied', 'failed'))
    )
BEGIN
    SELECT RAISE(ABORT, 'factory_patch_sets: contenido, aprobación o transición no válida');
END;
