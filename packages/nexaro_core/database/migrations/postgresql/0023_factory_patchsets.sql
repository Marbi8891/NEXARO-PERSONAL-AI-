-- PatchSets de la Fábrica: propuestas inmutables y aprobaciones vinculadas a su hash.
CREATE TABLE factory_patchsets (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    task_id text NOT NULL CHECK (length(task_id) BETWEEN 1 AND 100),
    patchset_sha256 char(64) NOT NULL,
    payload_json text NOT NULL CHECK (length(payload_json) <= 1200000),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    approved_sha256 char(64),
    approved_by uuid REFERENCES users(id) ON DELETE SET NULL,
    approved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (status = 'approved' AND approved_sha256 = patchset_sha256
            AND approved_by = owner_user_id AND approved_at IS NOT NULL)
        OR (status <> 'approved' AND approved_sha256 IS NULL
            AND approved_by IS NULL AND approved_at IS NULL)
    )
);
CREATE INDEX idx_factory_patchsets_owner_project
    ON factory_patchsets(owner_user_id, project_id, created_at DESC);

CREATE FUNCTION factory_patchsets_project_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status <> 'pending' OR NOT EXISTS (
        SELECT 1 FROM projects
        WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id
    ) THEN
        RAISE EXCEPTION 'factory_patchsets: el proyecto debe ser del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER factory_patchsets_project_owner
    BEFORE INSERT ON factory_patchsets
    FOR EACH ROW EXECUTE FUNCTION factory_patchsets_project_owner();

CREATE FUNCTION factory_patchsets_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.patchset_sha256 <> NEW.patchset_sha256
        OR OLD.payload_json <> NEW.payload_json
        OR OLD.owner_user_id <> NEW.owner_user_id
        OR OLD.project_id <> NEW.project_id
        OR OLD.task_id <> NEW.task_id
        OR (OLD.status = 'pending' AND NEW.status NOT IN ('pending', 'approved', 'rejected', 'expired'))
        OR (OLD.status <> 'pending' AND (
            NEW.status <> OLD.status
            OR OLD.approved_sha256 IS DISTINCT FROM NEW.approved_sha256
            OR OLD.approved_by IS DISTINCT FROM NEW.approved_by
            OR OLD.approved_at IS DISTINCT FROM NEW.approved_at
        )) THEN
        RAISE EXCEPTION 'factory_patchsets: la propuesta aprobada es inmutable';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER factory_patchsets_immutable
    BEFORE UPDATE ON factory_patchsets
    FOR EACH ROW EXECUTE FUNCTION factory_patchsets_immutable();
