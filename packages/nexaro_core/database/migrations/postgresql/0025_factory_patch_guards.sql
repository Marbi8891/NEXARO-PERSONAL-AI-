ALTER TABLE factory_workspaces ADD COLUMN relative_path_key TEXT NOT NULL DEFAULT '';
UPDATE factory_workspaces SET relative_path_key = lower(relative_path) WHERE relative_path_key = '';
CREATE INDEX idx_factory_workspaces_path_key ON factory_workspaces(relative_path_key);

CREATE OR REPLACE FUNCTION guard_factory_workspace_path_overlap() RETURNS trigger AS $workspace_overlap$
BEGIN
    PERFORM pg_advisory_xact_lock(72419384021);
    IF NEW.relative_path_key = ''
        OR NEW.relative_path_key <> lower(NEW.relative_path)
        OR EXISTS (
        SELECT 1 FROM factory_workspaces
        WHERE relative_path_key = NEW.relative_path_key
            OR left(NEW.relative_path_key, length(relative_path_key) + 1)
                = relative_path_key || '/'
            OR left(relative_path_key, length(NEW.relative_path_key) + 1)
                = NEW.relative_path_key || '/'
    ) THEN
        RAISE EXCEPTION 'factory_workspaces: los workspaces no pueden solaparse';
    END IF;
    RETURN NEW;
END;
$workspace_overlap$ LANGUAGE plpgsql;

CREATE TRIGGER factory_workspace_path_overlap_insert
BEFORE INSERT ON factory_workspaces
FOR EACH ROW EXECUTE FUNCTION guard_factory_workspace_path_overlap();

-- Inmutabilidad de PatchSets y transiciones supervisadas (ADR-0043).
CREATE OR REPLACE FUNCTION guard_factory_workspace_update() RETURNS trigger AS $workspace_guard$
BEGIN
    IF NEW.owner_user_id IS DISTINCT FROM OLD.owner_user_id
        OR NEW.relative_path IS DISTINCT FROM OLD.relative_path
        OR NEW.relative_path_key IS DISTINCT FROM OLD.relative_path_key
        OR (
            NEW.project_id IS NOT NULL
            AND NOT EXISTS (
                SELECT 1 FROM projects
                WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
            )
        ) THEN
        RAISE EXCEPTION 'factory_workspaces: owner, path o project no válido';
    END IF;
    RETURN NEW;
END;
$workspace_guard$ LANGUAGE plpgsql;

CREATE TRIGGER factory_workspace_owner_update
BEFORE UPDATE OF owner_user_id, relative_path, relative_path_key, project_id ON factory_workspaces
FOR EACH ROW EXECUTE FUNCTION guard_factory_workspace_update();

CREATE OR REPLACE FUNCTION require_factory_patch_pending_insert() RETURNS trigger AS $pending_patch$
BEGIN
    IF NEW.status <> 'pending_approval'
        OR NEW.approved_hash IS NOT NULL
        OR NEW.approved_at IS NOT NULL
        OR NEW.applied_at IS NOT NULL
        OR NEW.failure_reason <> '' THEN
        RAISE EXCEPTION 'factory_patch_sets: la propuesta debe crearse pendiente';
    END IF;
    RETURN NEW;
END;
$pending_patch$ LANGUAGE plpgsql;

CREATE TRIGGER factory_patch_set_pending_insert
BEFORE INSERT ON factory_patch_sets
FOR EACH ROW EXECUTE FUNCTION require_factory_patch_pending_insert();

CREATE OR REPLACE FUNCTION guard_factory_patch_set_update() RETURNS trigger AS $patch_guard$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
        OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
        OR NEW.owner_user_id IS DISTINCT FROM OLD.owner_user_id
        OR NEW.task_id IS DISTINCT FROM OLD.task_id
        OR NEW.summary IS DISTINCT FROM OLD.summary
        OR NEW.patch_json IS DISTINCT FROM OLD.patch_json
        OR NEW.patch_hash IS DISTINCT FROM OLD.patch_hash
        OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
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
            AND NEW.approved_hash IS DISTINCT FROM OLD.approved_hash
        )
        OR (
            OLD.approved_at IS NULL
            AND NEW.approved_at IS NOT NULL
            AND NOT (OLD.status = 'pending_approval' AND NEW.status = 'approved')
        )
        OR (
            OLD.approved_at IS NOT NULL
            AND NEW.approved_at IS DISTINCT FROM OLD.approved_at
        )
        OR (
            OLD.applied_at IS NULL
            AND NEW.applied_at IS NOT NULL
            AND NEW.status <> 'applied'
        )
        OR (
            OLD.applied_at IS NOT NULL
            AND NEW.applied_at IS DISTINCT FROM OLD.applied_at
        )
        OR (
            OLD.failure_reason <> ''
            AND NEW.failure_reason IS DISTINCT FROM OLD.failure_reason
        )
        OR (
            NEW.failure_reason <> ''
            AND NEW.status <> 'failed'
        )
        OR (
            NEW.status IN ('approved', 'applying', 'applied', 'conflict', 'failed')
            AND (NEW.approved_hash IS DISTINCT FROM NEW.patch_hash OR NEW.approved_at IS NULL)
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
        ) THEN
        RAISE EXCEPTION 'factory_patch_sets: contenido, aprobación o transición no válida';
    END IF;
    RETURN NEW;
END;
$patch_guard$ LANGUAGE plpgsql;

CREATE TRIGGER factory_patch_set_immutable
BEFORE UPDATE ON factory_patch_sets
FOR EACH ROW EXECUTE FUNCTION guard_factory_patch_set_update();
