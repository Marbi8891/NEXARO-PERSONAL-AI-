-- Integración a la que pertenece una clave de API (ADR-0055). Par de sqlite/0024_api_key_integration.sql.
ALTER TABLE api_keys ADD COLUMN integration text CHECK (integration IS NULL OR integration = 'pld');
CREATE INDEX idx_api_keys_integration ON api_keys(integration) WHERE integration IS NOT NULL;
