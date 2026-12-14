-- Fábrica F1, modo AUDIT (ADR-EAP-004). Par de sqlite/0036. Solo añade tablas, con RLS.
CREATE TABLE factory_repositories (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider IN ('github')),
    owner text NOT NULL CHECK (length(owner) BETWEEN 1 AND 39),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, organization_id),
    UNIQUE (organization_id, provider, owner, name)
);

CREATE TABLE factory_audits (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL,
    repository_id uuid NOT NULL,
    ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 200),
    commit_sha text CHECK (commit_sha IS NULL OR length(commit_sha) = 40),
    tree_digest text CHECK (tree_digest IS NULL OR length(tree_digest) = 64),
    file_count integer CHECK (file_count IS NULL OR file_count >= 0),
    skipped_count integer CHECK (skipped_count IS NULL OR skipped_count >= 0),
    status text NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    error_kind text CHECK (error_kind IS NULL OR length(error_kind) <= 64),
    run_id uuid,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (id, organization_id),
    FOREIGN KEY (repository_id, organization_id)
        REFERENCES factory_repositories(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_factory_audits_repo ON factory_audits(repository_id, created_at);

CREATE TABLE factory_findings (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL,
    audit_id uuid NOT NULL,
    tool text NOT NULL CHECK (length(tool) BETWEEN 1 AND 32),
    rule text NOT NULL CHECK (length(rule) BETWEEN 1 AND 100),
    severity text NOT NULL CHECK (severity IN
        ('critical', 'high', 'medium', 'low', 'informational')),
    path text NOT NULL CHECK (length(path) BETWEEN 1 AND 1024),
    line integer NOT NULL CHECK (line >= 0),
    message text NOT NULL CHECK (length(message) <= 500),
    fingerprint text NOT NULL CHECK (length(fingerprint) = 64),
    UNIQUE (audit_id, fingerprint),
    FOREIGN KEY (audit_id, organization_id)
        REFERENCES factory_audits(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_factory_findings_audit ON factory_findings(audit_id, severity);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['factory_repositories', 'factory_audits', 'factory_findings'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING (organization_id = nullif(current_setting(''nexaro.organization_id'', true), '''')::uuid)
                 WITH CHECK (organization_id = nullif(current_setting(''nexaro.organization_id'', true), '''')::uuid)',
            t);
    END LOOP;
END $$;
