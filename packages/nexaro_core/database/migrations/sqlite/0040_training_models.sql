-- NEXARO Training, incremento 6 (ADR-TRAIN-005). Par de postgresql/0040. Solo añade una tabla.
-- Registro de modelos AFINADOS: un adaptador por trabajo de entrenamiento, con su ciclo de vida.
-- Complementa al registro de APEX (que describe lo instalado en Ollama sin guardar nada). El
-- historial de cambios de estado está en audit_events (target_type = 'training_model').
CREATE TABLE training_models (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE REFERENCES training_jobs(id),
    dataset_id TEXT NOT NULL REFERENCES training_datasets(id),
    name TEXT NOT NULL UNIQUE CHECK (length(name) BETWEEN 3 AND 120),
    base_model_id TEXT NOT NULL REFERENCES training_sources(id),
    base_ollama TEXT NOT NULL,
    gguf_path TEXT NOT NULL,
    gguf_sha256 TEXT NOT NULL CHECK (length(gguf_sha256) = 64),
    status TEXT NOT NULL DEFAULT 'registered'
        CHECK (status IN ('registered', 'published', 'approved', 'active', 'retired', 'rejected')),
    evaluation_json TEXT NOT NULL DEFAULT '{}',
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    published_at TIMESTAMP,
    activated_at TIMESTAMP
);
-- Como mucho un modelo activo por dataset (especialización): el rollback reactiva el anterior.
CREATE UNIQUE INDEX idx_training_models_active ON training_models(dataset_id) WHERE status = 'active';
