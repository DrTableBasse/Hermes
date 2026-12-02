-- 031 : rapport hebdomadaire, vérification des nouveaux, contestations.
CREATE TABLE IF NOT EXISTS moderation_reports (
    week_start DATE PRIMARY KEY,
    sent_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS member_checks (
    id         SERIAL PRIMARY KEY,
    guild_id   BIGINT NOT NULL,
    user_id    BIGINT NOT NULL,
    reasons    TEXT[] NOT NULL DEFAULT '{}',
    message_id BIGINT,
    status     VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','kicked','left')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at TIMESTAMPTZ,
    decided_by VARCHAR(100)
);
CREATE INDEX IF NOT EXISTS idx_member_checks_user ON member_checks(guild_id, user_id);
CREATE INDEX IF NOT EXISTS idx_member_checks_created ON member_checks(guild_id, created_at DESC);

CREATE TABLE IF NOT EXISTS appeals (
    id                SERIAL PRIMARY KEY,
    guild_id          BIGINT NOT NULL,
    user_id           BIGINT NOT NULL,
    ticket_channel_id BIGINT,
    status            VARCHAR(10) NOT NULL DEFAULT 'open' CHECK (status IN ('open','accepted','rejected')),
    reason            TEXT NOT NULL DEFAULT '',
    opened_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at        TIMESTAMPTZ,
    decided_by        VARCHAR(100)
);
CREATE INDEX IF NOT EXISTS idx_appeals_user ON appeals(guild_id, user_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_appeals_one_open ON appeals(guild_id, user_id) WHERE status = 'open';
