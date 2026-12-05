-- Ancienneté des membres. Données personnelles : effaçable sur demande (RGPD) :
-- DELETE FROM member_tenure WHERE user_id = … (tenure_milestones, sans date d'arrivée, est gardée
-- pour ne pas féliciter à nouveau ; l'effacer aussi relancerait les annonces).
-- member_tenure : une ligne par membre, joined_at jamais écrasé (ON CONFLICT DO NOTHING côté bot).
CREATE TABLE IF NOT EXISTS member_tenure (
    user_id     BIGINT PRIMARY KEY,
    joined_at   TIMESTAMPTZ NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('discord_backfill', 'join_event')),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- tenure_milestones : un palier (années pleines) atteint par membre, annoncé une seule fois.
CREATE TABLE IF NOT EXISTS tenure_milestones (
    user_id     BIGINT NOT NULL,
    years       SMALLINT NOT NULL CHECK (years > 0),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    announced   BOOLEAN NOT NULL,
    PRIMARY KEY (user_id, years)
);
