-- Registro de agentes (Enterprise M2, ADR-EAP-002). Par de sqlite/0026_agent_registry.sql.
-- Número provisional: se renumera al fusionar (docs/enterprise/MIGRATION_TRIAGE.md).
ALTER TABLE agents ADD COLUMN role text NOT NULL DEFAULT 'worker'
    CHECK (role IN ('coordinator', 'worker', 'supervisor'));
ALTER TABLE agents ADD COLUMN current_version integer NOT NULL DEFAULT 1 CHECK (current_version >= 1);

CREATE TABLE agent_versions (
    organization_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    version integer NOT NULL CHECK (version >= 1),
    role text NOT NULL CHECK (role IN ('coordinator', 'worker', 'supervisor')),
    base_agent text NOT NULL,
    instructions text NOT NULL,
    tools jsonb NOT NULL,
    model text,
    capabilities jsonb NOT NULL DEFAULT '[]'::jsonb,
    autonomy_level integer NOT NULL CHECK (autonomy_level BETWEEN 1 AND 4),
    execution_limits jsonb NOT NULL,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (agent_id, version),
    FOREIGN KEY (agent_id, organization_id)
        REFERENCES agents(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_agent_versions_org ON agent_versions(organization_id, agent_id);

CREATE FUNCTION agent_versions_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'agent_versions: una versión es inmutable';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER agent_versions_immutable BEFORE UPDATE ON agent_versions
FOR EACH ROW EXECUTE FUNCTION agent_versions_immutable();

-- Misma política por organización que `agents` (0002).
ALTER TABLE agent_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_versions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON agent_versions
    USING (organization_id = nullif(current_setting('nexaro.organization_id', true), '')::uuid)
    WITH CHECK (organization_id = nullif(current_setting('nexaro.organization_id', true), '')::uuid);

INSERT INTO agent_versions (organization_id, agent_id, version, role, base_agent, instructions,
                            tools, model, capabilities, autonomy_level, execution_limits,
                            created_by, created_at)
SELECT organization_id, id, 1, 'worker', base_agent, system_prompt, tools, model, '[]'::jsonb, 2,
       '{"max_cost_usd":0.0,"max_delegation_depth":0,"max_output_tokens":20000,"max_seconds":600,"max_steps":20,"max_tool_calls":20}'::jsonb,
       created_by, COALESCE(updated_at, created_at)
FROM agents;
