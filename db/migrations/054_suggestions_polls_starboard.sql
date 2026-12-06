-- Chantier 5 : suggestions avec votes, sondages, starboard. Idempotente.
CREATE TABLE IF NOT EXISTS suggestions (
    id          SERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    content     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'considered', 'approved', 'rejected', 'done')),
    channel_id  BIGINT,
    message_id  BIGINT,
    staff_note  TEXT,
    decided_by  BIGINT,
    decided_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_suggestions_user ON suggestions (user_id, created_at);

CREATE TABLE IF NOT EXISTS suggestion_votes (
    suggestion_id INTEGER NOT NULL REFERENCES suggestions(id) ON DELETE CASCADE,
    user_id       BIGINT NOT NULL,
    vote          SMALLINT NOT NULL CHECK (vote IN (1, -1)),
    PRIMARY KEY (suggestion_id, user_id)
);

CREATE TABLE IF NOT EXISTS polls (
    id          SERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    creator_id  BIGINT NOT NULL,
    question    TEXT NOT NULL,
    options     JSONB NOT NULL,
    multiple    BOOLEAN NOT NULL DEFAULT FALSE,
    ends_at     TIMESTAMPTZ NOT NULL,
    closed      BOOLEAN NOT NULL DEFAULT FALSE,
    channel_id  BIGINT,
    message_id  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_polls_open ON polls (closed, ends_at);

CREATE TABLE IF NOT EXISTS poll_votes (
    poll_id    INTEGER NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
    user_id    BIGINT NOT NULL,
    option_idx SMALLINT NOT NULL,
    PRIMARY KEY (poll_id, user_id, option_idx)
);

-- Un message mis en avant : une seule ligne par message d'origine.
CREATE TABLE IF NOT EXISTS starboard_posts (
    message_id       BIGINT PRIMARY KEY,
    channel_id       BIGINT NOT NULL,
    author_id        BIGINT NOT NULL,
    board_message_id BIGINT,
    stars            INTEGER NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
