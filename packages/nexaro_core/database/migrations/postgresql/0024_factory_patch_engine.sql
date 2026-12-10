-- Patch Engine y workspaces supervisados (ADR-0043).
CREATE TABLE factory_workspaces (
    id TEXT PRIMARY KEY,
    owner_user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id UUID REFERENCES projects(id) ON DELETE SET NULL,
    relative_path TEXT NOT NULL UNIQUE CHECK (length(relative_path) BETWEEN 1 AND 240),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_factory_workspaces_owner
    ON factory_workspaces(owner_user_id, updated_at);

CREATE OR REPLACE FUNCTION check_factory_workspace_project_owner() RETURNS trigger AS $workspace_owner$
BEGIN
    IF NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects
        WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
    ) THEN
        RAISE EXCEPTION 'factory_workspaces: project owner mismatch';
    END IF;
    RETURN NEW;
END;
$workspace_owner$ LANGUAGE plpgsql;

CREATE TRIGGER factory_workspace_project_owner_insert
BEFORE INSERT ON factory_workspaces
FOR EACH ROW EXECUTE FUNCTION check_factory_workspace_project_owner();

CREATE TABLE factory_patch_sets (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES factory_workspaces(id) ON DELETE CASCADE,
    owner_user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL DEFAULT '' CHECK (length(task_id) <= 64),
    summary TEXT NOT NULL CHECK (length(summary) BETWEEN 1 AND 500),
    status TEXT NOT NULL DEFAULT 'pending_approval' CHECK (status IN
        ('pending_approval', 'approved', 'applying', 'applied', 'conflict', 'failed', 'rejected', 'expired')),
    patch_json TEXT NOT NULL CHECK (length(patch_json) <= 1500000),
    patch_hash TEXT NOT NULL CHECK (length(patch_hash) = 64),
    approved_hash TEXT CHECK (approved_hash IS NULL OR length(approved_hash) = 64),
    failure_reason TEXT NOT NULL DEFAULT '' CHECK (length(failure_reason) <= 500),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    approved_at TIMESTAMP,
    applied_at TIMESTAMP,
    expires_at TIMESTAMP NOT NULL
);
CREATE INDEX idx_factory_patch_sets_workspace
    ON factory_patch_sets(workspace_id, created_at);
CREATE INDEX idx_factory_patch_sets_owner
    ON factory_patch_sets(owner_user_id, status, created_at);

CREATE OR REPLACE FUNCTION check_factory_patch_owner() RETURNS trigger AS $patch_owner$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM factory_workspaces
        WHERE id = NEW.workspace_id AND owner_user_id = NEW.owner_user_id
    ) THEN
        RAISE EXCEPTION 'factory_patch_sets: workspace owner mismatch';
    END IF;
    RETURN NEW;
END;
$patch_owner$ LANGUAGE plpgsql;

CREATE TRIGGER factory_patch_owner_insert
BEFORE INSERT ON factory_patch_sets
FOR EACH ROW EXECUTE FUNCTION check_factory_patch_owner();
