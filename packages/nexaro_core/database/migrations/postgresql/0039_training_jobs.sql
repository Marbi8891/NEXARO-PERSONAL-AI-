-- NEXARO Training, incremento 5 (ADR-TRAIN-004). Par de sqlite/0039. Solo añade una tabla.
CREATE TABLE training_jobs (
    id uuid PRIMARY KEY,
    dataset_version_id uuid NOT NULL REFERENCES training_dataset_versions(id),
    base_model_id text NOT NULL REFERENCES training_sources(id),
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    params_json text NOT NULL,
    metrics_json text NOT NULL DEFAULT '{}',
    error text CHECK (error IS NULL OR length(error) <= 2000),
    output_path text,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);
CREATE INDEX idx_training_jobs_status ON training_jobs(status, created_at);
