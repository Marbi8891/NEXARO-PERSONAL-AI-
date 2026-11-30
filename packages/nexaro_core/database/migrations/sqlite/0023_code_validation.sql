-- Code Validation Engine (ADR-0041). Ver postgresql/0023_code_validation.sql.
-- Una validación es del usuario que la pide (nadie más la ve) y, si viene del chat, se borra con
-- su conversación. Informe, historial de intentos y archivos finales en JSON: se leen siempre
-- juntos. El historial no guarda el código de cada intento, solo errores, modelo y tiempos.
CREATE TABLE code_validations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'VERIFIED',
        'PARTIALLY_VERIFIED', 'NOT_EXECUTED', 'FAILED', 'error')),
    request TEXT NOT NULL DEFAULT '' CHECK (length(request) <= 8000),
    self_correction INTEGER NOT NULL DEFAULT 1 CHECK (self_correction IN (0, 1)),
    generation_model TEXT,
    correction_model TEXT,
    routing TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    stop_reason TEXT,
    error TEXT,
    report TEXT,
    history TEXT,
    files TEXT,
    logs TEXT,
    duration_ms INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP
);
CREATE INDEX idx_code_validations_user ON code_validations(user_id, created_at);
