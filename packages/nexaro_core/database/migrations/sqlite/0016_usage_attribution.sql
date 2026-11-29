-- Atribución del uso de modelos (ADR-0029): desde qué experiencia, con qué agente base y en qué
-- proyecto se hizo cada llamada. Ver postgresql/0016_usage_attribution.sql.
-- NULL en filas anteriores y en llamadas sin ese dato (p. ej. claves de API sin proyecto).
-- Sin claves foráneas: es un registro histórico; borrar un proyecto no debe borrar ni bloquear su uso.
ALTER TABLE model_usage ADD COLUMN experience TEXT;
ALTER TABLE model_usage ADD COLUMN agent TEXT;
ALTER TABLE model_usage ADD COLUMN project_id TEXT;
CREATE INDEX idx_model_usage_experience ON model_usage (experience, created_at);
