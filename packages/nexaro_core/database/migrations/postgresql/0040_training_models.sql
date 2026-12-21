-- NEXARO Training, incremento 6 (ADR-TRAIN-005). Par de sqlite/0040. Solo añade una tabla.
CREATE TABLE training_models (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE REFERENCES training_jobs(id),
    dataset_id uuid NOT NULL REFERENCES training_datasets(id),
    name text NOT NULL UNIQUE CHECK (length(name) BETWEEN 3 AND 120),
    base_model_id text NOT NULL REFERENCES training_sources(id),
    base_ollama text NOT NULL,
    gguf_path text NOT NULL,
    gguf_sha256 text NOT NULL CHECK (length(gguf_sha256) = 64),
    status text NOT NULL DEFAULT 'registered'
        CHECK (status IN ('registered', 'published', 'approved', 'active', 'retired', 'rejected')),
    evaluation_json text NOT NULL DEFAULT '{}',
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    activated_at timestamptz
);
CREATE UNIQUE INDEX idx_training_models_active ON training_models(dataset_id) WHERE status = 'active';
