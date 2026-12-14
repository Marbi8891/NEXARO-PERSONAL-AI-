-- Activación de herramientas por organización (Enterprise M6). Par de sqlite/0034.
CREATE TABLE organization_tools (
    organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    tool_name text NOT NULL CHECK (length(tool_name) BETWEEN 1 AND 64),
    enabled boolean NOT NULL,
    updated_by uuid REFERENCES users(id) ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organization_id, tool_name)
);

ALTER TABLE organization_tools ENABLE ROW LEVEL SECURITY;
ALTER TABLE organization_tools FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON organization_tools
    USING (organization_id = nullif(current_setting('nexaro.organization_id', true), '')::uuid)
    WITH CHECK (organization_id = nullif(current_setting('nexaro.organization_id', true), '')::uuid);
