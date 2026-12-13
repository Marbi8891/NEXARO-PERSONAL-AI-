-- Prompt Packs (ADR-0053 / M1). Paridad con sqlite/0025_prompt_packs.sql.
CREATE TABLE prompt_packs (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    pack_id text NOT NULL CHECK (length(pack_id) BETWEEN 3 AND 80),
    version text NOT NULL CHECK (length(version) BETWEEN 5 AND 40),
    name text NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 1000),
    manifest jsonb NOT NULL CHECK (length(manifest::text) <= 1000000),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, pack_id, version),
    UNIQUE (id, organization_id)
);
CREATE INDEX idx_prompt_packs_org ON prompt_packs(organization_id, name);

CREATE TABLE prompt_pack_installs (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    pack_id text NOT NULL CHECK (length(pack_id) BETWEEN 3 AND 80),
    version text NOT NULL CHECK (length(version) BETWEEN 5 AND 40),
    installed_prompt_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
    skipped_prompt_names jsonb NOT NULL DEFAULT '[]'::jsonb,
    installed_by uuid REFERENCES users(id) ON DELETE SET NULL,
    installed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, pack_id, version)
);
CREATE INDEX idx_prompt_pack_installs_org ON prompt_pack_installs(organization_id, installed_at DESC);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['prompt_packs', 'prompt_pack_installs'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
             USING (organization_id = nullif(current_setting(''nexaro.organization_id'', true), '''')::uuid)
             WITH CHECK (organization_id = nullif(current_setting(''nexaro.organization_id'', true), '''')::uuid)',
            t);
    END LOOP;
END $$;
