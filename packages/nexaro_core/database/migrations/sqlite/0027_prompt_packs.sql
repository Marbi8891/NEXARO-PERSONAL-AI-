-- Prompt Packs (ADR-0053 / M1). Manifiestos versionados y registro idempotente de instalación.
CREATE TABLE prompt_packs (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    pack_id TEXT NOT NULL CHECK (length(pack_id) BETWEEN 3 AND 80),
    version TEXT NOT NULL CHECK (length(version) BETWEEN 5 AND 40),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 1000),
    manifest TEXT NOT NULL CHECK (length(manifest) <= 1000000),
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (organization_id, pack_id, version),
    UNIQUE (id, organization_id)
);
CREATE INDEX idx_prompt_packs_org ON prompt_packs(organization_id, name);

CREATE TABLE prompt_pack_installs (
    id TEXT PRIMARY KEY,
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    pack_id TEXT NOT NULL CHECK (length(pack_id) BETWEEN 3 AND 80),
    version TEXT NOT NULL CHECK (length(version) BETWEEN 5 AND 40),
    installed_prompt_ids TEXT NOT NULL DEFAULT '[]',
    skipped_prompt_names TEXT NOT NULL DEFAULT '[]',
    installed_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    installed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (organization_id, pack_id, version)
);
CREATE INDEX idx_prompt_pack_installs_org ON prompt_pack_installs(organization_id, installed_at DESC);
