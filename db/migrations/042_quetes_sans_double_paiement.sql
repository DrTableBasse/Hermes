-- Un seul paiement (XP et pièces) par membre pour chaque (period, week_start, difficulty) : un redéploiement crée de
-- nouvelles quêtes, qui ne doivent pas être repayées. week_start : le jour (quêtes du jour) ou le lundi (semaine).
CREATE TABLE IF NOT EXISTS quest_payouts (
    user_id    BIGINT     NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    period     VARCHAR(6) NOT NULL,
    week_start DATE       NOT NULL,
    difficulty VARCHAR(6) NOT NULL,
    PRIMARY KEY (user_id, period, week_start, difficulty)
);

-- Récompenses déjà versées avant cette migration.
INSERT INTO quest_payouts (user_id, period, week_start, difficulty)
SELECT p.user_id, q.period, q.week_start, q.difficulty
FROM user_quest_progress p JOIN weekly_quests q ON q.id = p.quest_id
WHERE p.xp_claimed
ON CONFLICT DO NOTHING;

-- Là où xp_claimed bascule (bot et site) : si la clé est déjà payée, la ligne n'est pas modifiée, donc rien n'est
-- renvoyé à l'appelant (pas d'XP) et le déclencheur `quest_coins` ne part pas.
CREATE OR REPLACE FUNCTION guard_quest_payout() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO quest_payouts (user_id, period, week_start, difficulty)
    SELECT NEW.user_id, q.period, q.week_start, q.difficulty FROM weekly_quests q WHERE q.id = NEW.quest_id
    ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS quest_payout_once ON user_quest_progress;
CREATE TRIGGER quest_payout_once BEFORE UPDATE OF xp_claimed ON user_quest_progress
    FOR EACH ROW WHEN (NEW.xp_claimed AND NOT OLD.xp_claimed) EXECUTE FUNCTION guard_quest_payout();
