-- Événements communautaires (chantier 4, livraison 3). `events` désigne déjà les tombolas et paris.
-- La base porte tout l'état ; le bot seul agit sur Discord et le rattrape après un redémarrage.
CREATE TABLE IF NOT EXISTS community_event_config (
    id                  BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    announce_channel_id BIGINT,
    category_id         BIGINT,
    max_minutes         INTEGER NOT NULL DEFAULT 240 CHECK (max_minutes BETWEEN 15 AND 240)
);
INSERT INTO community_event_config (id) VALUES (TRUE) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS community_events (
    id               SERIAL PRIMARY KEY,
    guild_id         BIGINT NOT NULL,
    title            TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 100),
    description      TEXT NOT NULL DEFAULT '' CHECK (char_length(description) <= 1000),
    game_key         TEXT REFERENCES site_games(key) ON DELETE SET NULL,
    starts_at        TIMESTAMPTZ NOT NULL,
    ends_at          TIMESTAMPTZ NOT NULL,
    capacity         INTEGER CHECK (capacity BETWEEN 1 AND 99),
    organizer_id     BIGINT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'done', 'cancelled')),
    channel_id       BIGINT,
    message_id       BIGINT,
    thread_id        BIGINT,
    voice_channel_id BIGINT,
    start_announced  BOOLEAN NOT NULL DEFAULT FALSE,
    warned           BOOLEAN NOT NULL DEFAULT FALSE,
    closed_at        TIMESTAMPTZ,
    report           JSONB,
    report_published BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT community_events_range CHECK (
        ends_at - starts_at BETWEEN INTERVAL '15 minutes' AND INTERVAL '4 hours')
);
CREATE INDEX IF NOT EXISTS idx_community_events_status ON community_events (status, starts_at);

-- 'yes' = « Je viens » (compte dans les places), 'maybe' = « Peut-être ». « Je ne viens plus » efface la ligne.
-- signed_at : première réponse ; yes_at : passage à « Je viens » (un rappel déjà passé n'est pas envoyé).
CREATE TABLE IF NOT EXISTS community_event_signups (
    event_id  INTEGER NOT NULL REFERENCES community_events(id) ON DELETE CASCADE,
    user_id   BIGINT NOT NULL,
    answer    TEXT NOT NULL CHECK (answer IN ('yes', 'maybe')),
    signed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    yes_at    TIMESTAMPTZ,
    PRIMARY KEY (event_id, user_id)
);

-- Indépendante des inscriptions : se retirer puis revenir ne rejoue aucun rappel.
CREATE TABLE IF NOT EXISTS community_event_reminders (
    event_id INTEGER NOT NULL REFERENCES community_events(id) ON DELETE CASCADE,
    user_id  BIGINT NOT NULL,
    kind     TEXT NOT NULL CHECK (kind IN ('day', 'hour', 'start')),
    sent_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (event_id, user_id, kind)
);

-- Présence seule : aucun message du salon n'est conservé.
CREATE TABLE IF NOT EXISTS community_event_presence (
    id        BIGSERIAL PRIMARY KEY,
    event_id  INTEGER NOT NULL REFERENCES community_events(id) ON DELETE CASCADE,
    user_id   BIGINT NOT NULL,
    joined_at TIMESTAMPTZ NOT NULL,
    left_at   TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS community_event_presence_open
    ON community_event_presence (event_id, user_id) WHERE left_at IS NULL;

-- Réponse 'yes', 'maybe' ou 'no'. Statut : 'ok', 'invalid', 'not_found', 'cancelled', 'ended',
-- 'started' (les inscriptions ferment au début) ou 'full'. Le verrou de ligne sur l'événement
-- empêche le site et Discord de dépasser la capacité.
CREATE OR REPLACE FUNCTION community_event_signup(p_event INT, p_user BIGINT, p_answer TEXT)
RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE
    v_event community_events%ROWTYPE;
    v_taken INTEGER;
BEGIN
    IF p_answer IS NULL OR p_answer NOT IN ('yes', 'maybe', 'no') THEN
        RETURN 'invalid';
    END IF;
    SELECT * INTO v_event FROM community_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'not_found';
    ELSIF v_event.status = 'cancelled' THEN
        RETURN 'cancelled';
    ELSIF v_event.status = 'done' OR v_event.ends_at <= clock_timestamp() THEN
        RETURN 'ended';
    ELSIF v_event.starts_at <= clock_timestamp() THEN
        RETURN 'started';
    END IF;
    IF p_answer = 'no' THEN
        DELETE FROM community_event_signups s WHERE s.event_id = p_event AND s.user_id = p_user;
        RETURN 'ok';
    END IF;
    IF p_answer = 'yes' AND v_event.capacity IS NOT NULL THEN
        SELECT count(*) INTO v_taken FROM community_event_signups s
            WHERE s.event_id = p_event AND s.answer = 'yes' AND s.user_id <> p_user;
        IF v_taken >= v_event.capacity THEN
            RETURN 'full';
        END IF;
    END IF;
    INSERT INTO community_event_signups AS s (event_id, user_id, answer, signed_at, yes_at)
    VALUES (p_event, p_user, p_answer, clock_timestamp(),
            CASE WHEN p_answer = 'yes' THEN clock_timestamp() END)
    ON CONFLICT (event_id, user_id) DO UPDATE SET
        answer = EXCLUDED.answer,
        yes_at = CASE WHEN EXCLUDED.answer <> 'yes' THEN NULL
                      WHEN s.answer = 'yes' THEN s.yes_at
                      ELSE EXCLUDED.yes_at END;
    RETURN 'ok';
END $$;
