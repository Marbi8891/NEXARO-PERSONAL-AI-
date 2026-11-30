-- Code Validation Engine (ADR-0041). Mismas columnas y reglas que sqlite/0023_code_validation.sql.
CREATE TABLE code_validations (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    conversation_id text REFERENCES conversations(id) ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'VERIFIED',
        'PARTIALLY_VERIFIED', 'NOT_EXECUTED', 'FAILED', 'error')),
    request text NOT NULL DEFAULT '' CHECK (length(request) <= 8000),
    self_correction boolean NOT NULL DEFAULT true,
    generation_model text,
    correction_model text,
    routing jsonb,
    attempts integer NOT NULL DEFAULT 0,
    stop_reason text,
    error text,
    report jsonb,
    history jsonb,
    files jsonb,
    logs text,
    duration_ms integer,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX idx_code_validations_user ON code_validations(user_id, created_at);
