-- Chantier 7 : alertes live Twitch / nouvelles vidéos YouTube. Idempotente.
CREATE TABLE IF NOT EXISTS live_sources (
    id                 SERIAL PRIMARY KEY,
    guild_id           BIGINT NOT NULL,
    platform           TEXT NOT NULL CHECK (platform IN ('twitch', 'youtube')),
    external_id        TEXT NOT NULL,           -- login Twitch (minuscules) ou identifiant de chaîne YouTube (UC…)
    display_name       TEXT NOT NULL,
    discord_channel_id BIGINT NOT NULL,
    ping_role_id       BIGINT,
    seeded             BOOLEAN NOT NULL DEFAULT FALSE,  -- YouTube : le premier passage note l'existant sans l'annoncer
    created_by         BIGINT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (platform, external_id, discord_channel_id)
);

-- Une ligne par annonce faite : jamais deux fois la même diffusion ou la même vidéo.
CREATE TABLE IF NOT EXISTS live_announced (
    source_id    INTEGER NOT NULL REFERENCES live_sources(id) ON DELETE CASCADE,
    item_id      TEXT NOT NULL,
    announced_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (source_id, item_id)
);
