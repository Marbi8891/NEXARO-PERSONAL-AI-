-- Herramientas MCP y concesión de herramientas del registro (Enterprise M6b, ADR-EAP-005).
-- Par de sqlite/0035. `mcp_tools` es de la instancia (como los servidores en Compose): sin RLS.
ALTER TABLE agent_versions ADD COLUMN registry_tools jsonb NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE mcp_tools (
    name text PRIMARY KEY CHECK (length(name) BETWEEN 1 AND 64),
    server text NOT NULL CHECK (length(server) BETWEEN 1 AND 32),
    tool text NOT NULL CHECK (length(tool) BETWEEN 1 AND 128),
    description text CHECK (description IS NULL OR length(description) <= 2000),
    input_schema jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('unclassified', 'classified', 'unsupported')),
    unsupported_reason text CHECK (unsupported_reason IS NULL OR length(unsupported_reason) <= 300),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    contract_json jsonb,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    classified_by uuid REFERENCES users(id) ON DELETE SET NULL,
    classified_at timestamptz,
    CHECK ((status = 'classified') = (contract_json IS NOT NULL)),
    UNIQUE (server, tool)
);
