-- 027 : notifications push (Web Push). Rien n'est envoyé sans abonnement explicite du membre.
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    endpoint   TEXT NOT NULL UNIQUE,
    p256dh     TEXT NOT NULL,
    auth       TEXT NOT NULL,
    user_agent TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user ON push_subscriptions (user_id);

CREATE TABLE IF NOT EXISTS push_preferences (
    user_id   BIGINT PRIMARY KEY,
    lfg       BOOLEAN NOT NULL DEFAULT TRUE,
    lfg_games TEXT[] NOT NULL DEFAULT '{}',
    bell      BOOLEAN NOT NULL DEFAULT FALSE,
    alerts    BOOLEAN NOT NULL DEFAULT FALSE
);

-- Curseur du dernier user_notifications poussé (une ligne par flux).
CREATE TABLE IF NOT EXISTS push_state (
    key   TEXT PRIMARY KEY,
    value BIGINT NOT NULL
);
