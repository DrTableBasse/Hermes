-- 028 : automod — réglages étendus (détections, strikes, rôle de mute, anti-raid) et dossiers de cas.
-- Le rôle de mute par défaut est le rôle « mute » existant du serveur.
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS words_enabled         BOOLEAN DEFAULT TRUE;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS spam_enabled          BOOLEAN DEFAULT TRUE;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS mentions_enabled      BOOLEAN DEFAULT TRUE;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS invites_enabled       BOOLEAN DEFAULT TRUE;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS raid_enabled          BOOLEAN DEFAULT TRUE;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS strike_threshold      INTEGER DEFAULT 5;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS strike_window_days    INTEGER DEFAULT 7;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS mute_role_id          BIGINT  DEFAULT 777129457227923456;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS invite_whitelist      TEXT[]  DEFAULT '{}';
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS exempt_channel_ids    BIGINT[] DEFAULT '{}';
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS exempt_role_ids       BIGINT[] DEFAULT '{}';
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS raid_threshold        INTEGER DEFAULT 8;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS raid_window_seconds   INTEGER DEFAULT 60;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS raid_account_age_days INTEGER DEFAULT 7;
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS reminder_hours        INTEGER DEFAULT 24;
ALTER TABLE automod_config ALTER COLUMN spam_threshold      SET DEFAULT 6;
ALTER TABLE automod_config ALTER COLUMN spam_window_seconds SET DEFAULT 2;

CREATE TABLE IF NOT EXISTS automod_cases (
    id                SERIAL PRIMARY KEY,
    guild_id          BIGINT NOT NULL,
    user_id           BIGINT NOT NULL,
    ticket_channel_id BIGINT,
    status            VARCHAR(10) NOT NULL DEFAULT 'open',  -- open | lifted | kicked | closed
    opened_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at        TIMESTAMPTZ,
    decided_by        VARCHAR(100),
    decision          VARCHAR(20),
    last_reminder_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_automod_cases_status ON automod_cases(guild_id, status);
CREATE INDEX IF NOT EXISTS idx_automod_cases_user   ON automod_cases(user_id);
