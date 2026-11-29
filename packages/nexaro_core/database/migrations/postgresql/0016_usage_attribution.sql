-- Atribución del uso de modelos (ADR-0029). Mismas columnas que sqlite/0016_usage_attribution.sql.
ALTER TABLE model_usage ADD COLUMN experience text;
ALTER TABLE model_usage ADD COLUMN agent text;
ALTER TABLE model_usage ADD COLUMN project_id text;
CREATE INDEX idx_model_usage_experience ON model_usage (experience, created_at);
