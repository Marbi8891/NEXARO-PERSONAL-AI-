-- Perfiles de estilo de Writing (ADR-0057).
-- Solo guarda preferencias explícitas; nunca muestras ni textos fuente.
CREATE TABLE writing_style_profiles (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 300),
    instructions TEXT NOT NULL CHECK (length(instructions) BETWEEN 1 AND 2000),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (owner_user_id, name)
);
CREATE INDEX idx_writing_style_profiles_owner
    ON writing_style_profiles(owner_user_id, updated_at);
