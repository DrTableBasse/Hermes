-- 026 : annonces « Qui joue ce soir ? » (site) et réponses « Je viens ».
-- Aucun message Discord n'est lié à ces tables. Une annonce est active tant qu'elle n'est pas
-- annulée et que son départ date de moins de 2 h (règle appliquée par web-api).
CREATE TABLE IF NOT EXISTS lfg_posts (
    id           BIGSERIAL PRIMARY KEY,
    game_key     TEXT NOT NULL REFERENCES site_games(key) ON DELETE CASCADE,
    user_id      BIGINT NOT NULL,
    starts_at    TIMESTAMPTZ NOT NULL,
    slots        SMALLINT NOT NULL CHECK (slots BETWEEN 1 AND 9),
    note         TEXT CHECK (note IS NULL OR char_length(note) <= 140),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_lfg_posts_starts ON lfg_posts (starts_at) WHERE cancelled_at IS NULL;
-- Une seule annonce non annulée par membre et par jeu (les expirées sont annulées avant l'insertion).
CREATE UNIQUE INDEX IF NOT EXISTS uq_lfg_one_active ON lfg_posts (user_id, game_key) WHERE cancelled_at IS NULL;

CREATE TABLE IF NOT EXISTS lfg_joins (
    post_id   BIGINT NOT NULL REFERENCES lfg_posts(id) ON DELETE CASCADE,
    user_id   BIGINT NOT NULL,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (post_id, user_id)
);
