-- NEXARO Training, incremento 5 (ADR-TRAIN-004). Par de postgresql/0039. Solo añade una tabla.
-- Un trabajo entrena un adaptador LoRA sobre UNA versión aprobada de un dataset. El backend lo
-- encola y publica su especificación en el volumen de entrenamiento; el servicio `trainer` (sin red
-- y sin acceso a esta base) la ejecuta y deja su estado en ficheros que el backend sincroniza.
CREATE TABLE training_jobs (
    id TEXT PRIMARY KEY,
    dataset_version_id TEXT NOT NULL REFERENCES training_dataset_versions(id),
    base_model_id TEXT NOT NULL REFERENCES training_sources(id),
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    params_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    error TEXT CHECK (error IS NULL OR length(error) <= 2000),
    output_path TEXT,
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP,
    finished_at TIMESTAMP
);
CREATE INDEX idx_training_jobs_status ON training_jobs(status, created_at);
