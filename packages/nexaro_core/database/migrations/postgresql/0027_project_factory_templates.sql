-- Instanciaciones de plantillas versionadas e inmutables (ADR-0042).
CREATE TABLE factory_template_instantiations (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL UNIQUE REFERENCES factory_workspaces(id) ON DELETE CASCADE,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    template_id TEXT NOT NULL CHECK (length(template_id) BETWEEN 1 AND 80),
    template_version TEXT NOT NULL CHECK (length(template_version) BETWEEN 1 AND 32),
    template_checksum TEXT NOT NULL CHECK (length(template_checksum) = 64),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_factory_template_instantiations_owner
    ON factory_template_instantiations(owner_user_id, created_at);

CREATE OR REPLACE FUNCTION check_factory_template_owner() RETURNS trigger AS $template_owner$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM factory_workspaces
        WHERE id = NEW.workspace_id AND owner_user_id = NEW.owner_user_id
    ) THEN
        RAISE EXCEPTION 'factory_template_instantiations: workspace owner mismatch';
    END IF;
    RETURN NEW;
END;
$template_owner$ LANGUAGE plpgsql;

CREATE TRIGGER factory_template_owner_insert
BEFORE INSERT ON factory_template_instantiations
FOR EACH ROW EXECUTE FUNCTION check_factory_template_owner();
