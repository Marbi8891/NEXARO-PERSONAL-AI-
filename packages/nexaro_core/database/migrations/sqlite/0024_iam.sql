-- NEXARO IAM (ADR-0053): sesiones con nivel de autenticación, MFA (TOTP, códigos de
-- recuperación, passkeys) y recuperación de contraseña. Ver postgresql/0024_iam.sql.
-- Solo se añaden columnas y tablas: nada existente se modifica ni se borra.
-- Secretos: el TOTP se guarda cifrado (AES-256-GCM); códigos y tokens, solo su SHA-256.

-- Sesiones: nivel de autenticación (1 = contraseña, 2 = MFA o passkey), actividad para la
-- caducidad por inactividad, última reautenticación y datos del dispositivo para el usuario.
ALTER TABLE sessions ADD COLUMN aal INTEGER NOT NULL DEFAULT 1 CHECK (aal IN (1, 2));
ALTER TABLE sessions ADD COLUMN auth_method TEXT NOT NULL DEFAULT 'password'
    CHECK (auth_method IN ('password', 'passkey'));
ALTER TABLE sessions ADD COLUMN last_seen_at TEXT;
ALTER TABLE sessions ADD COLUMN reauth_at TEXT;
ALTER TABLE sessions ADD COLUMN user_agent TEXT
    CHECK (user_agent IS NULL OR length(user_agent) <= 256);
ALTER TABLE sessions ADD COLUMN ip TEXT CHECK (ip IS NULL OR length(ip) <= 64);
CREATE INDEX idx_sessions_user_revoked ON sessions(user_id, revoked_at);

ALTER TABLE users ADD COLUMN last_login_at TEXT;
ALTER TABLE users ADD COLUMN password_changed_at TEXT;

-- TOTP (RFC 6238). confirmed_at NULL = alta empezada y sin confirmar (no protege todavía).
-- last_used_step impide reutilizar un código dentro de su ventana.
CREATE TABLE user_totp (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    secret_enc TEXT NOT NULL CHECK (length(secret_enc) BETWEEN 16 AND 512),
    confirmed_at INTEGER,
    last_used_step INTEGER NOT NULL DEFAULT 0 CHECK (last_used_step >= 0),
    created_at INTEGER NOT NULL
);

CREATE TABLE recovery_codes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL UNIQUE CHECK (length(code_hash) = 64),
    created_at INTEGER NOT NULL,
    used_at INTEGER
);
CREATE INDEX idx_recovery_codes_user ON recovery_codes(user_id, used_at);

-- Passkeys (WebAuthn). credential_id en base64url; la clave pública en COSE.
CREATE TABLE user_passkeys (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credential_id TEXT NOT NULL UNIQUE CHECK (length(credential_id) BETWEEN 16 AND 1400),
    public_key BLOB NOT NULL,
    sign_count INTEGER NOT NULL DEFAULT 0 CHECK (sign_count >= 0),
    transports TEXT NOT NULL DEFAULT '' CHECK (length(transports) <= 200),
    aaguid TEXT NOT NULL DEFAULT '' CHECK (length(aaguid) <= 64),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    backed_up INTEGER NOT NULL DEFAULT 0 CHECK (backed_up IN (0, 1)),
    created_at INTEGER NOT NULL,
    last_used_at INTEGER
);
CREATE INDEX idx_user_passkeys_user ON user_passkeys(user_id);

-- Retos WebAuthn de un solo uso. user_id NULL = inicio de sesión sin contraseña.
CREATE TABLE webauthn_challenges (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('register', 'authenticate')),
    challenge TEXT NOT NULL CHECK (length(challenge) BETWEEN 16 AND 256),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK (expires_at > created_at),
    used_at INTEGER
);
CREATE INDEX idx_webauthn_challenges_expiry ON webauthn_challenges(expires_at);

-- Recuperación de contraseña: un solo uso, caducidad corta, solo el hash del token.
CREATE TABLE password_reset_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK (expires_at > created_at),
    used_at INTEGER
);
CREATE INDEX idx_password_reset_tokens_user ON password_reset_tokens(user_id, used_at);

INSERT OR IGNORE INTO app_settings (key, value) VALUES ('mfa_required_all', '0');
