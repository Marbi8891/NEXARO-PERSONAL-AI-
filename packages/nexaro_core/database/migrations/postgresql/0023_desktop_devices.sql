-- Credenciales revocables por instalación de NEXARO IDE.
CREATE TABLE desktop_pairings (
    id text PRIMARY KEY,
    device_name text NOT NULL CHECK (char_length(device_name) BETWEEN 1 AND 80),
    user_code_hash text NOT NULL UNIQUE,
    verifier_hash text NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'approved', 'consumed', 'rejected', 'expired')),
    user_id uuid REFERENCES users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    approved_at timestamptz,
    consumed_at timestamptz
);
CREATE INDEX idx_desktop_pairings_expiry ON desktop_pairings(status, expires_at);

CREATE TABLE desktop_devices (
    id text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    token_hash text NOT NULL UNIQUE,
    token_prefix text NOT NULL,
    scopes text NOT NULL DEFAULT 'chat:write,conversations:read',
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    last_used_at timestamptz,
    revoked_at timestamptz
);
CREATE INDEX idx_desktop_devices_user ON desktop_devices(user_id, created_at);
