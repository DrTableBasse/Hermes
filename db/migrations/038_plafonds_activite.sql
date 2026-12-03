-- Compteurs quotidiens (Europe/Paris) : vocal au quart d'heure et plafond d'XP d'activité.
CREATE TABLE IF NOT EXISTS activity_daily (
    user_id       BIGINT  NOT NULL,
    day           DATE    NOT NULL,
    voice_minutes INTEGER NOT NULL DEFAULT 0,
    xp            INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);

-- p_source 'message' : p_amount = XP demandée, 1 pièce. 'voice' : p_amount = minutes ;
-- 10 XP par quart d'heure cumulé dans la journée, 1 pièce par 12 minutes (5 à l'heure).
-- L'XP est bornée à p_cap par jour ; les pièces ont leur propre plafond (wafi_move).
CREATE OR REPLACE FUNCTION activity_grant(p_user BIGINT, p_source TEXT, p_amount INTEGER, p_cap INTEGER)
RETURNS TABLE (granted_xp INTEGER, coins INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_day   DATE := (NOW() AT TIME ZONE 'Europe/Paris')::date;
    v_voice INTEGER;
    v_done  INTEGER;
    v_xp    INTEGER := p_amount;
    v_coins INTEGER := 1;
    v_add   INTEGER := 0;
BEGIN
    INSERT INTO activity_daily (user_id, day) VALUES (p_user, v_day) ON CONFLICT DO NOTHING;
    SELECT a.voice_minutes, a.xp INTO v_voice, v_done FROM activity_daily a
        WHERE a.user_id = p_user AND a.day = v_day FOR UPDATE;
    IF p_source = 'voice' THEN
        v_add := GREATEST(p_amount, 0);
        v_xp := 10 * ((v_voice + v_add) / 15 - v_voice / 15);
        v_coins := (v_voice + v_add) / 12 - v_voice / 12;
    END IF;
    v_xp := GREATEST(LEAST(v_xp, p_cap - v_done), 0);
    UPDATE activity_daily a SET voice_minutes = a.voice_minutes + v_add, xp = a.xp + v_xp
        WHERE a.user_id = p_user AND a.day = v_day;
    RETURN QUERY SELECT v_xp, v_coins;
END $$;
