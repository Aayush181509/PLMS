-- ============================================================================
-- PLMS Database Schema
-- Synced from Django migrations: 0001_initial, 0002_invite_fields, 0003_email_verification
-- PostgreSQL 16 (Docker)
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ---------------------------------------------------------------------------
-- identities — anchor record, id is the universal subject_id
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS identities (
    id                      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email                   VARCHAR(254) NOT NULL UNIQUE,
    email_verified          BOOLEAN NOT NULL DEFAULT FALSE,
    email_verification_token VARCHAR(64) UNIQUE,
    email_verification_expires_at TIMESTAMPTZ,
    name                    VARCHAR(200) NOT NULL DEFAULT '',
    role                    VARCHAR(20) NOT NULL,
    org_id                  VARCHAR(100),
    contact_no              VARCHAR(30) NOT NULL DEFAULT '',
    account_status          VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    invite_token            VARCHAR(64) UNIQUE,
    invite_token_expires_at TIMESTAMPTZ,
    failed_login_attempts   INTEGER NOT NULL DEFAULT 0,
    account_locked_until    TIMESTAMPTZ,
    last_login_at           TIMESTAMPTZ,
    last_login_ip           INET,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_identities_email ON identities(email);
CREATE INDEX IF NOT EXISTS idx_identities_role ON identities(role);
CREATE INDEX IF NOT EXISTS idx_identities_invite_token ON identities(invite_token);
CREATE INDEX IF NOT EXISTS idx_identities_email_verification_token ON identities(email_verification_token);

-- ---------------------------------------------------------------------------
-- credentials — one way to prove an identity (v1: PASSWORD only)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS credentials (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    identity_id     UUID NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
    credential_type VARCHAR(20) NOT NULL DEFAULT 'PASSWORD',
    secret_hash     TEXT NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    last_used_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(identity_id, credential_type)
);

CREATE INDEX IF NOT EXISTS idx_credentials_identity ON credentials(identity_id);

-- ---------------------------------------------------------------------------
-- sessions — one login on one device, refresh tokens rotate within
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sessions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    identity_id     UUID NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
    created_ip      INET,
    user_agent      TEXT NOT NULL DEFAULT '',
    device_label    VARCHAR(100) NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ NOT NULL,
    revoked_at      TIMESTAMPTZ,
    revoke_reason   VARCHAR(30)
);

CREATE INDEX IF NOT EXISTS idx_sessions_identity ON sessions(identity_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);

-- ---------------------------------------------------------------------------
-- refresh_tokens — opaque, hashed, single-use-per-rotation
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS refresh_tokens (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id      UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    token_hash      VARCHAR(64) NOT NULL UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ NOT NULL,
    replaced_by_id  UUID UNIQUE REFERENCES refresh_tokens(id) ON DELETE SET NULL,
    replaced_at     TIMESTAMPTZ,
    revoked_at      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_refresh_tokens_session ON refresh_tokens(session_id);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_token_hash ON refresh_tokens(token_hash);

-- ---------------------------------------------------------------------------
-- security_events — immutable audit trail
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS security_events (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    identity_id     UUID REFERENCES identities(id) ON DELETE CASCADE,
    event_type      VARCHAR(50) NOT NULL,
    ip_address      INET,
    metadata        JSONB NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_security_events_identity ON security_events(identity_id);
CREATE INDEX IF NOT EXISTS idx_security_events_created ON security_events(created_at);

-- ---------------------------------------------------------------------------
-- role_permissions — admin-defined override replacing hard-coded defaults
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS role_permissions (
    role            VARCHAR(20) PRIMARY KEY,
    permissions     JSONB NOT NULL DEFAULT '[]',
    updated_by      VARCHAR(200) NOT NULL DEFAULT '',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- user_permissions — per-user grant/revoke on top of role permissions
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_permissions (
    identity_id     UUID PRIMARY KEY REFERENCES identities(id) ON DELETE CASCADE,
    granted         JSONB NOT NULL DEFAULT '[]',
    revoked         JSONB NOT NULL DEFAULT '[]',
    updated_by      VARCHAR(200) NOT NULL DEFAULT '',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
