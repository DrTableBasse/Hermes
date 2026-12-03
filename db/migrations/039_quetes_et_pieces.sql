-- Les pièces se méritent : quêtes du jour et de la semaine par difficulté (3 / 6 / 10 pièces, hors plafonds),
-- gains passifs faibles (vocal 1/h, messages 1 pour 30, 5 par jour), bump 5 (2 par jour), 60/jour et 300/semaine.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'quest_templates' AND column_name = 'difficulty') THEN
        ALTER TABLE quest_templates ADD COLUMN difficulty VARCHAR(6) NOT NULL DEFAULT 'easy' CHECK (difficulty IN ('easy', 'medium', 'hard'));
        ALTER TABLE quest_templates ADD COLUMN period VARCHAR(6) NOT NULL DEFAULT 'weekly' CHECK (period IN ('daily', 'weekly'));
        ALTER TABLE weekly_quests ADD COLUMN difficulty VARCHAR(6) NOT NULL DEFAULT 'easy' CHECK (difficulty IN ('easy', 'medium', 'hard'));
        ALTER TABLE weekly_quests ADD COLUMN period VARCHAR(6) NOT NULL DEFAULT 'weekly' CHECK (period IN ('daily', 'weekly'));
        -- Classement initial d'après la récompense en XP ; réglable ensuite sur le site.
        UPDATE quest_templates SET difficulty = CASE WHEN xp_reward <= 30 THEN 'easy' WHEN xp_reward <= 80 THEN 'medium' ELSE 'hard' END;
        UPDATE weekly_quests SET difficulty = CASE WHEN xp_reward <= 30 THEN 'easy' WHEN xp_reward <= 80 THEN 'medium' ELSE 'hard' END;
        INSERT INTO quest_templates (title, description, quest_type, target_value, xp_reward, icon, difficulty, period) VALUES
        ('Bonjour tout le monde', 'Envoyer 5 messages', 'messages', 5, 10, '👋', 'easy', 'daily'),
        ('Petit passage vocal', 'Passer 15 minutes en vocal', 'voice_minutes', 15, 10, '🎤', 'easy', 'daily'),
        ('Un petit pouce', 'Donner 3 réactions', 'reactions_given', 3, 10, '👍', 'easy', 'daily'),
        ('Conversation du jour', 'Envoyer 25 messages', 'messages', 25, 20, '💬', 'medium', 'daily'),
        ('Une heure au chaud', 'Passer 1h en vocal', 'voice_minutes', 60, 20, '🎙️', 'medium', 'daily'),
        ('Coup de pouce', 'Bumper le serveur 1 fois', 'bumps', 1, 20, '📣', 'medium', 'daily'),
        ('Moulin du jour', 'Envoyer 75 messages', 'messages', 75, 35, '📢', 'hard', 'daily'),
        ('Pilier du vocal', 'Passer 3h en vocal', 'voice_minutes', 180, 35, '📻', 'hard', 'daily');
    END IF;
END $$;

-- Tire une quête par difficulté (modèles actifs de la période) et remplace les quêtes de cette période.
CREATE OR REPLACE FUNCTION quest_deploy(p_period TEXT, p_start DATE, p_end DATE)
RETURNS INTEGER LANGUAGE plpgsql AS $$
DECLARE v_count INTEGER;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('quest_deploy'));
    IF NOT EXISTS (SELECT 1 FROM quest_templates WHERE is_enabled AND period = p_period) THEN
        RETURN 0;
    END IF;
    UPDATE weekly_quests SET is_active = FALSE WHERE is_active AND period = p_period;
    INSERT INTO weekly_quests (title, description, quest_type, target_value, xp_reward, icon, week_start, week_end, difficulty, period)
    SELECT DISTINCT ON (t.difficulty) t.title, t.description, t.quest_type, t.target_value, t.xp_reward, t.icon,
           p_start, p_end, t.difficulty, t.period
    FROM quest_templates t WHERE t.is_enabled AND t.period = p_period
    ORDER BY t.difficulty, random();
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END $$;

-- Mouvement atomique. kind 'earn' : plafonné à p_cap par jour (Paris). Retourne le montant appliqué
-- (0 si le plafond est atteint ou le solde insuffisant) et le solde.
CREATE OR REPLACE FUNCTION wafi_move(p_user BIGINT, p_delta INTEGER, p_kind TEXT, p_reason TEXT,
                                     p_actor TEXT DEFAULT NULL, p_cap INTEGER DEFAULT NULL)
RETURNS TABLE (applied INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_delta   INTEGER := p_delta;
    v_today   INTEGER;
    v_since   TIMESTAMPTZ;
    v_week    TIMESTAMPTZ;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    -- Hors quêtes : p_cap par jour et 300 par semaine (Paris), activité et bumps confondus.
    IF p_kind IN ('earn', 'bump') AND p_cap IS NOT NULL THEN
        v_since := date_trunc('day', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
        v_week := date_trunc('week', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
        SELECT COALESCE(SUM(l.delta), 0) INTO v_today FROM wafi_ledger l
            WHERE l.user_id = p_user AND l.kind IN ('earn', 'bump') AND l.created_at >= v_since;
        v_delta := LEAST(v_delta, p_cap - v_today);
        SELECT COALESCE(SUM(l.delta), 0) INTO v_today FROM wafi_ledger l
            WHERE l.user_id = p_user AND l.kind IN ('earn', 'bump') AND l.created_at >= v_week;
        v_delta := GREATEST(LEAST(v_delta, 300 - v_today), 0);
        -- Deux bumps payés par membre et par jour.
        IF p_kind = 'bump' AND (SELECT count(*) FROM wafi_ledger l
                WHERE l.user_id = p_user AND l.kind = 'bump' AND l.created_at >= v_since) >= 2 THEN
            v_delta := 0;
        END IF;
    END IF;
    IF v_delta = 0 OR v_balance + v_delta < 0 THEN
        RETURN QUERY SELECT 0, v_balance;
        RETURN;
    END IF;
    UPDATE wallets w SET balance = w.balance + v_delta WHERE w.user_id = p_user;
    INSERT INTO wafi_ledger (user_id, delta, kind, reason, actor)
    VALUES (p_user, v_delta, p_kind, p_reason, p_actor);
    RETURN QUERY SELECT v_delta, v_balance + v_delta;
END $$;

-- Pièces de quête versées au moment (unique) où la récompense est marquée versée.
CREATE OR REPLACE FUNCTION pay_quest_coins() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM wafi_move(NEW.user_id,
        (SELECT CASE q.difficulty WHEN 'hard' THEN 10 WHEN 'medium' THEN 6 ELSE 3 END FROM weekly_quests q WHERE q.id = NEW.quest_id),
        'quest', (SELECT 'Quête : ' || q.title FROM weekly_quests q WHERE q.id = NEW.quest_id));
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS quest_coins ON user_quest_progress;
CREATE TRIGGER quest_coins AFTER UPDATE OF xp_claimed ON user_quest_progress
    FOR EACH ROW WHEN (NEW.xp_claimed AND NOT OLD.xp_claimed) EXECUTE FUNCTION pay_quest_coins();

ALTER TABLE activity_daily ADD COLUMN IF NOT EXISTS messages INTEGER NOT NULL DEFAULT 0;
ALTER TABLE activity_daily ADD COLUMN IF NOT EXISTS coins INTEGER NOT NULL DEFAULT 0;

-- XP : message = p_amount, vocal = 10 par quart d'heure cumulé, bornée à p_cap par jour.
-- Pièces passives : vocal 1 par heure cumulée, messages 1 pour 30 récompensés (2 au plus), 5 par jour en tout.
CREATE OR REPLACE FUNCTION activity_grant(p_user BIGINT, p_source TEXT, p_amount INTEGER, p_cap INTEGER)
RETURNS TABLE (granted_xp INTEGER, coins INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_day   DATE := (NOW() AT TIME ZONE 'Europe/Paris')::date;
    v_row   activity_daily%ROWTYPE;
    v_xp    INTEGER := p_amount;
    v_coins INTEGER := 0;
    v_add   INTEGER := 0;
    v_msg   INTEGER := 0;
BEGIN
    INSERT INTO activity_daily (user_id, day) VALUES (p_user, v_day) ON CONFLICT DO NOTHING;
    SELECT * INTO v_row FROM activity_daily a WHERE a.user_id = p_user AND a.day = v_day FOR UPDATE;
    IF p_source = 'voice' THEN
        v_add := GREATEST(p_amount, 0);
        v_xp := 10 * ((v_row.voice_minutes + v_add) / 15 - v_row.voice_minutes / 15);
        v_coins := (v_row.voice_minutes + v_add) / 60 - v_row.voice_minutes / 60;
    ELSE
        v_msg := 1;
        IF (v_row.messages + 1) % 30 = 0 AND v_row.messages + 1 <= 60 THEN v_coins := 1; END IF;
    END IF;
    v_xp := GREATEST(LEAST(v_xp, p_cap - v_row.xp), 0);
    v_coins := GREATEST(LEAST(v_coins, 5 - v_row.coins), 0);
    UPDATE activity_daily a SET voice_minutes = a.voice_minutes + v_add, messages = a.messages + v_msg,
        xp = a.xp + v_xp, coins = a.coins + v_coins
        WHERE a.user_id = p_user AND a.day = v_day;
    RETURN QUERY SELECT v_xp, v_coins;
END $$;
