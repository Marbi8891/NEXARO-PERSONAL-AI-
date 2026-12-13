-- Registro de agentes (Enterprise M2, ADR-EAP-002). Par de postgresql/0026_agent_registry.sql.
-- Solo añade: columnas en `agents` y la tabla `agent_versions`. No borra ni reescribe nada.
--
-- Una versión es una instantánea inmutable de lo que define el COMPORTAMIENTO de un agente: rol,
-- agente base, instrucciones, herramientas, modelo, capacidades, autonomía y límites. Nombre,
-- descripción, categoría y estado son metadatos: cambiarlos no crea versión. Una ejecución (M4)
-- guardará la versión que usó.
--
-- Número provisional: se renumera al fusionar (docs/enterprise/MIGRATION_TRIAGE.md).
ALTER TABLE agents ADD COLUMN role TEXT NOT NULL DEFAULT 'worker'
    CHECK (role IN ('coordinator', 'worker', 'supervisor'));
ALTER TABLE agents ADD COLUMN current_version INTEGER NOT NULL DEFAULT 1 CHECK (current_version >= 1);

CREATE TABLE agent_versions (
    organization_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version >= 1),
    role TEXT NOT NULL CHECK (role IN ('coordinator', 'worker', 'supervisor')),
    base_agent TEXT NOT NULL,
    instructions TEXT NOT NULL,
    tools TEXT NOT NULL,
    model TEXT,
    capabilities TEXT NOT NULL DEFAULT '[]',
    autonomy_level INTEGER NOT NULL CHECK (autonomy_level BETWEEN 1 AND 4),
    execution_limits TEXT NOT NULL,
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (agent_id, version),
    FOREIGN KEY (agent_id, organization_id)
        REFERENCES agents(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX idx_agent_versions_org ON agent_versions(organization_id, agent_id);

-- Inmutable: ninguna columna cambia después de insertarla.
CREATE TRIGGER agent_versions_immutable BEFORE UPDATE ON agent_versions
BEGIN
    SELECT RAISE(ABORT, 'agent_versions: una versión es inmutable');
END;

-- Versión 1 de cada agente existente con sus datos actuales: las rutas siguen respondiendo igual.
-- Límites por defecto de `ExecutionLimits` (products/agent_runtime/contracts.py), JSON canónico.
-- Autonomía 2 (L2): nivel inicial de una organización (AUTONOMY_MODEL).
INSERT INTO agent_versions (organization_id, agent_id, version, role, base_agent, instructions,
                            tools, model, capabilities, autonomy_level, execution_limits,
                            created_by, created_at)
SELECT organization_id, id, 1, 'worker', base_agent, system_prompt, tools, model, '[]', 2,
       '{"max_cost_usd":0.0,"max_delegation_depth":0,"max_output_tokens":20000,"max_seconds":600,"max_steps":20,"max_tool_calls":20}',
       created_by, COALESCE(updated_at, created_at)
FROM agents;
