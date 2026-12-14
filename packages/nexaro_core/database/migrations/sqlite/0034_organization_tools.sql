-- Activación de herramientas por organización (Enterprise M6). Par de postgresql/0034.
-- Sin fila, vale el valor por defecto del contrato: activa si no tiene efectos, desactivada si los
-- tiene (products/agent_runtime/tools.py). Solo añade una tabla.
CREATE TABLE organization_tools (
    organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    tool_name TEXT NOT NULL CHECK (length(tool_name) BETWEEN 1 AND 64),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (organization_id, tool_name)
);
