-- PatchSets de la Fábrica: propuestas inmutables y aprobaciones vinculadas a su hash.
CREATE TABLE factory_patchsets (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL CHECK (length(task_id) BETWEEN 1 AND 100),
    patchset_sha256 TEXT NOT NULL CHECK (length(patchset_sha256) = 64),
    payload_json TEXT NOT NULL CHECK (length(payload_json) <= 1200000),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    approved_sha256 TEXT,
    approved_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    approved_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (status = 'approved' AND approved_sha256 = patchset_sha256
            AND approved_by = owner_user_id AND approved_at IS NOT NULL)
        OR (status <> 'approved' AND approved_sha256 IS NULL
            AND approved_by IS NULL AND approved_at IS NULL)
    )
);
CREATE INDEX idx_factory_patchsets_owner_project
    ON factory_patchsets(owner_user_id, project_id, created_at DESC);

CREATE TRIGGER factory_patchsets_project_owner_insert
BEFORE INSERT ON factory_patchsets
WHEN NEW.status <> 'pending' OR NOT EXISTS (
    SELECT 1 FROM projects
    WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
)
BEGIN
    SELECT RAISE(ABORT, 'factory_patchsets: el proyecto debe ser del mismo propietario');
END;

CREATE TRIGGER factory_patchsets_immutable_update
BEFORE UPDATE ON factory_patchsets
WHEN OLD.patchset_sha256 <> NEW.patchset_sha256
    OR OLD.payload_json <> NEW.payload_json
    OR OLD.owner_user_id <> NEW.owner_user_id
    OR OLD.project_id <> NEW.project_id
    OR OLD.task_id <> NEW.task_id
    OR (OLD.status = 'pending' AND NEW.status NOT IN ('pending', 'approved', 'rejected', 'expired'))
    OR (OLD.status <> 'pending' AND (
        NEW.status <> OLD.status
        OR OLD.approved_sha256 IS NOT NEW.approved_sha256
        OR OLD.approved_by IS NOT NEW.approved_by
        OR OLD.approved_at IS NOT NEW.approved_at
    ))
BEGIN
    SELECT RAISE(ABORT, 'factory_patchsets: la propuesta aprobada es inmutable');
END;
