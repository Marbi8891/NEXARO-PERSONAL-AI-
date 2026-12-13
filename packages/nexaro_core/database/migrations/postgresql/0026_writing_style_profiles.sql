-- Perfiles de estilo de Writing (ADR-0057). Paridad con SQLite.
CREATE TABLE writing_style_profiles (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 300),
    instructions text NOT NULL CHECK (length(instructions) BETWEEN 1 AND 2000),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_user_id, name)
);
CREATE INDEX idx_writing_style_profiles_owner
    ON writing_style_profiles(owner_user_id, updated_at);
