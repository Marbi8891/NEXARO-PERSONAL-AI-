-- Fábrica F1, modo AUDIT (ADR-EAP-004). Par de postgresql/0036. Solo añade tablas.
-- Toda fila lleva organization_id y FK compuestas (ADR-0005): una auditoría no puede apuntar a un
-- repositorio de otra organización, ni un hallazgo a una auditoría ajena.
CREATE TABLE factory_repositories (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('github')),
    owner TEXT NOT NULL CHECK (length(owner) BETWEEN 1 AND 39),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (id, organization_id),
    UNIQUE (organization_id, provider, owner, name)
);

CREATE TABLE factory_audits (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL,
    repository_id TEXT NOT NULL,
    ref TEXT NOT NULL CHECK (length(ref) BETWEEN 1 AND 200),
    commit_sha TEXT CHECK (commit_sha IS NULL OR length(commit_sha) = 40),
    tree_digest TEXT CHECK (tree_digest IS NULL OR length(tree_digest) = 64),
    file_count INTEGER CHECK (file_count IS NULL OR file_count >= 0),
    skipped_count INTEGER CHECK (skipped_count IS NULL OR skipped_count >= 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    error_kind TEXT CHECK (error_kind IS NULL OR length(error_kind) <= 64),
    run_id TEXT,
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP,
    UNIQUE (id, organization_id),
    FOREIGN KEY (repository_id, organization_id)
        REFERENCES factory_repositories(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_factory_audits_repo ON factory_audits(repository_id, created_at);

CREATE TABLE factory_findings (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL,
    audit_id TEXT NOT NULL,
    tool TEXT NOT NULL CHECK (length(tool) BETWEEN 1 AND 32),
    rule TEXT NOT NULL CHECK (length(rule) BETWEEN 1 AND 100),
    severity TEXT NOT NULL CHECK (severity IN
        ('critical', 'high', 'medium', 'low', 'informational')),
    path TEXT NOT NULL CHECK (length(path) BETWEEN 1 AND 1024),
    line INTEGER NOT NULL CHECK (line >= 0),
    message TEXT NOT NULL CHECK (length(message) <= 500),
    fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64),
    UNIQUE (audit_id, fingerprint),
    FOREIGN KEY (audit_id, organization_id)
        REFERENCES factory_audits(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_factory_findings_audit ON factory_findings(audit_id, severity);
