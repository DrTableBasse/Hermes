-- Événements : inscriptions et capacité, sur une base jetable ; tout est annulé à la fin.
BEGIN;
DO $$
DECLARE v_id INT; v_other INT;
BEGIN
    INSERT INTO community_events (guild_id, title, starts_at, ends_at, capacity, organizer_id)
    VALUES (1, 'Soirée', now() + INTERVAL '2 days', now() + INTERVAL '2 days 2 hours', 2, 9)
    RETURNING id INTO v_id;

    ASSERT community_event_signup(v_id, 101, 'yes') = 'ok', 'premiere place';
    ASSERT community_event_signup(v_id, 102, 'yes') = 'ok', 'derniere place';
    ASSERT community_event_signup(v_id, 103, 'yes') = 'full', 'complet';
    ASSERT community_event_signup(v_id, 103, 'maybe') = 'ok', 'peut-etre hors places';
    ASSERT community_event_signup(v_id, 103, 'yes') = 'full', 'toujours complet';
    ASSERT (SELECT answer FROM community_event_signups WHERE event_id = v_id AND user_id = 103) = 'maybe', 'reponse gardee';
    ASSERT community_event_signup(v_id, 101, 'yes') = 'ok', 'deja inscrit : pas compte deux fois';
    ASSERT community_event_signup(v_id, 101, 'no') = 'ok', 'retrait';
    ASSERT NOT EXISTS (SELECT 1 FROM community_event_signups WHERE event_id = v_id AND user_id = 101), 'efface';
    ASSERT community_event_signup(v_id, 103, 'yes') = 'ok', 'place liberee';
    ASSERT (SELECT yes_at IS NOT NULL FROM community_event_signups WHERE event_id = v_id AND user_id = 103), 'yes_at';
    ASSERT community_event_signup(v_id, 103, 'maybe') = 'ok', 'retour a peut-etre';
    ASSERT (SELECT yes_at IS NULL FROM community_event_signups WHERE event_id = v_id AND user_id = 103), 'yes_at efface';
    ASSERT community_event_signup(v_id, 104, 'peut') = 'invalid', 'reponse inconnue';
    ASSERT community_event_signup(999999, 104, 'yes') = 'not_found', 'inconnu';

    INSERT INTO community_event_reminders (event_id, user_id, kind) VALUES (v_id, 102, 'day');
    ASSERT community_event_signup(v_id, 102, 'no') = 'ok', 'retrait apres rappel';
    ASSERT EXISTS (SELECT 1 FROM community_event_reminders WHERE event_id = v_id AND user_id = 102), 'trace gardee';

    UPDATE community_events SET status = 'cancelled' WHERE id = v_id;
    ASSERT community_event_signup(v_id, 105, 'yes') = 'cancelled', 'annule';
    ASSERT community_event_signup(v_id, 103, 'no') = 'cancelled', 'retrait sur annule';
    UPDATE community_events SET status = 'done' WHERE id = v_id;
    ASSERT community_event_signup(v_id, 105, 'yes') = 'ended', 'termine';

    INSERT INTO community_events (guild_id, title, starts_at, ends_at, organizer_id)
    VALUES (1, 'En cours', now() - INTERVAL '10 minutes', now() + INTERVAL '1 hour', 9) RETURNING id INTO v_other;
    ASSERT community_event_signup(v_other, 105, 'yes') = 'started', 'deja commence';
    UPDATE community_events SET starts_at = now() - INTERVAL '3 hours', ends_at = now() - INTERVAL '1 hour'
        WHERE id = v_other;
    ASSERT community_event_signup(v_other, 105, 'yes') = 'ended', 'plage passee';

    BEGIN
        INSERT INTO community_events (guild_id, title, starts_at, ends_at, organizer_id)
        VALUES (1, 'Trop long', now(), now() + INTERVAL '5 hours', 9);
        ASSERT FALSE, 'plus de 4 h refuse';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO community_event_presence (event_id, user_id, joined_at) VALUES (v_other, 1, now()), (v_other, 1, now());
        ASSERT FALSE, 'une seule presence ouverte';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    -- Limites des membres (migration 052) : valeurs par défaut, réglables, jamais négatives.
    ASSERT (SELECT member_creation AND member_weekly_max = 3 AND member_day_max = 1 AND day_max = 3
            FROM community_event_config), 'limites par defaut';
    UPDATE community_event_config SET member_weekly_max = 0, day_max = 0, member_creation = FALSE;
    ASSERT (SELECT NOT member_creation AND day_max = 0 AND member_weekly_max = 0 FROM community_event_config),
        'limites reglables, zero permis';
    BEGIN
        UPDATE community_event_config SET day_max = -1;
        ASSERT FALSE, 'limite negative refusee';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE community_event_config SET member_weekly_max = -1;
        ASSERT FALSE, 'limite hebdomadaire negative refusee';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;
ROLLBACK;
SELECT 'evenements OK';
