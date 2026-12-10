-- NEXARO IAM (ADR-0056). Par de sqlite/0024_iam.sql.
ALTER TABLE sessions ADD COLUMN aal smallint NOT NULL DEFAULT 1 CHECK (aal IN (1, 2));
ALTER TABLE sessions ADD COLUMN auth_method text NOT NULL DEFAULT 'password'
    CHECK (auth_method IN ('password', 'passkey'));
ALTER TABLE sessions ADD COLUMN last_seen_at timestamptz;
ALTER TABLE sessions ADD COLUMN reauth_at timestamptz;
ALTER TABLE sessions ADD COLUMN user_agent text
    CHECK (user_agent IS NULL OR length(user_agent) <= 256);
ALTER TABLE sessions ADD COLUMN ip text CHECK (ip IS NULL OR length(ip) <= 64);
CREATE INDEX idx_sessions_user_revoked ON sessions(user_id, revoked_at);

ALTER TABLE users ADD COLUMN last_login_at timestamptz;
ALTER TABLE users ADD COLUMN password_changed_at timestamptz;

CREATE TABLE user_totp (
    user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    secret_enc text NOT NULL CHECK (length(secret_enc) BETWEEN 16 AND 512),
    confirmed_at bigint,
    last_used_step bigint NOT NULL DEFAULT 0 CHECK (last_used_step >= 0),
    created_at bigint NOT NULL
);

CREATE TABLE recovery_codes (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash text NOT NULL UNIQUE CHECK (length(code_hash) = 64),
    created_at bigint NOT NULL,
    used_at bigint
);
CREATE INDEX idx_recovery_codes_user ON recovery_codes(user_id, used_at);

CREATE TABLE user_passkeys (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credential_id text NOT NULL UNIQUE CHECK (length(credential_id) BETWEEN 16 AND 1400),
    public_key bytea NOT NULL,
    sign_count bigint NOT NULL DEFAULT 0 CHECK (sign_count >= 0),
    transports text NOT NULL DEFAULT '' CHECK (length(transports) <= 200),
    aaguid text NOT NULL DEFAULT '' CHECK (length(aaguid) <= 64),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    backed_up boolean NOT NULL DEFAULT false,
    created_at bigint NOT NULL,
    last_used_at bigint
);
CREATE INDEX idx_user_passkeys_user ON user_passkeys(user_id);

CREATE TABLE webauthn_challenges (
    id uuid PRIMARY KEY,
    user_id uuid REFERENCES users(id) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('register', 'authenticate')),
    challenge text NOT NULL CHECK (length(challenge) BETWEEN 16 AND 256),
    created_at bigint NOT NULL,
    expires_at bigint NOT NULL CHECK (expires_at > created_at),
    used_at bigint
);
CREATE INDEX idx_webauthn_challenges_expiry ON webauthn_challenges(expires_at);

CREATE TABLE password_reset_tokens (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE CHECK (length(token_hash) = 64),
    created_at bigint NOT NULL,
    expires_at bigint NOT NULL CHECK (expires_at > created_at),
    used_at bigint
);
CREATE INDEX idx_password_reset_tokens_user ON password_reset_tokens(user_id, used_at);

INSERT INTO app_settings (key, value) VALUES ('mfa_required_all', '0')
    ON CONFLICT (key) DO NOTHING;
