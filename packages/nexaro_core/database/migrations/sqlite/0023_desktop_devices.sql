-- Credenciales revocables por instalación de NEXARO IDE.
CREATE TABLE desktop_pairings (
    id TEXT PRIMARY KEY,
    device_name TEXT NOT NULL CHECK (length(device_name) BETWEEN 1 AND 80),
    user_code_hash TEXT NOT NULL UNIQUE,
    verifier_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'consumed', 'rejected', 'expired')),
    user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    approved_at TEXT,
    consumed_at TEXT
);
CREATE INDEX idx_desktop_pairings_expiry ON desktop_pairings(status, expires_at);

CREATE TABLE desktop_devices (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    token_hash TEXT NOT NULL UNIQUE,
    token_prefix TEXT NOT NULL,
    scopes TEXT NOT NULL DEFAULT 'chat:write,conversations:read',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at TEXT
);
CREATE INDEX idx_desktop_devices_user ON desktop_devices(user_id, created_at);
