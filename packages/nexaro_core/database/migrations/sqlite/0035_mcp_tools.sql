-- Herramientas MCP y concesión de herramientas del registro (Enterprise M6b, ADR-EAP-005).
-- Par de postgresql/0035. Solo añade.
--
-- `agent_versions.registry_tools`: herramientas del registro (no de chat) concedidas a la versión;
-- forma parte de su comportamiento. Las versiones existentes no conceden ninguna.
ALTER TABLE agent_versions ADD COLUMN registry_tools TEXT NOT NULL DEFAULT '[]';

-- Herramientas que exponen los servidores MCP declarados en Compose. Una herramienta descubierta no
-- existe para los agentes hasta que un administrador la clasifica (`contract_json`). Si su esquema
-- de entrada cambia, vuelve a `unclassified` y se borra el contrato: otra revisión.
CREATE TABLE mcp_tools (
    name TEXT PRIMARY KEY CHECK (length(name) BETWEEN 1 AND 64),
    server TEXT NOT NULL CHECK (length(server) BETWEEN 1 AND 32),
    tool TEXT NOT NULL CHECK (length(tool) BETWEEN 1 AND 128),
    description TEXT CHECK (description IS NULL OR length(description) <= 2000),
    input_schema TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('unclassified', 'classified', 'unsupported')),
    unsupported_reason TEXT CHECK (unsupported_reason IS NULL OR length(unsupported_reason) <= 300),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    contract_json TEXT,
    discovered_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    classified_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    classified_at TIMESTAMP,
    CHECK ((status = 'classified') = (contract_json IS NOT NULL)),
    UNIQUE (server, tool)
);
