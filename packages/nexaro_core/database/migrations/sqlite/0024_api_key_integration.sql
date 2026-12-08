-- Integración a la que pertenece una clave de API (ADR-0055). Hoy solo Python Learning Dashboard
-- ('pld'). Sirve para atribuir su uso en el panel de administración y para el interruptor de la
-- integración. Par de postgresql/0024_api_key_integration.sql.
ALTER TABLE api_keys ADD COLUMN integration TEXT CHECK (integration IS NULL OR integration = 'pld');
CREATE INDEX idx_api_keys_integration ON api_keys(integration) WHERE integration IS NOT NULL;
