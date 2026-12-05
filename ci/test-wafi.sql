-- Vérifie wafi_move et wafi_buy sur une base jetable (schéma chargé au préalable).
DO $$
DECLARE r RECORD;
BEGIN
    SELECT * INTO r FROM wafi_move(1, 70, 'earn', 'msg', NULL, 100); ASSERT r.applied = 70, 'gain';
    SELECT * INTO r FROM wafi_move(1, 70, 'earn', 'msg', NULL, 100); ASSERT r.applied = 30, 'plafond';
    SELECT * INTO r FROM wafi_move(1, 5, 'earn', 'msg', NULL, 100);  ASSERT r.applied = 0, 'plafond atteint';
    SELECT * INTO r FROM wafi_move(1, -500, 'staff', 'x');           ASSERT r.applied = 0 AND r.new_balance = 100, 'jamais negatif';
    SELECT * INTO r FROM wafi_move(1, 50, 'staff', 'cadeau');        ASSERT r.new_balance = 150, 'staff hors plafond';
    INSERT INTO shop_items (id, kind, name, price, duration_days) VALUES (900, 'title', 'Titre', 120, 7);
    SELECT * INTO r FROM wafi_buy(1, 900); ASSERT r.status = 'bought' AND r.new_balance = 30, 'achat';
    SELECT * INTO r FROM wafi_buy(1, 900); ASSERT r.status = 'owned' AND r.new_balance = 30, 'double achat';
    SELECT * INTO r FROM wafi_buy(2, 900); ASSERT r.status = 'funds', 'sans argent';
    SELECT * INTO r FROM wafi_buy(1, 999); ASSERT r.status = 'unavailable', 'article inconnu';
    ASSERT (SELECT SUM(delta) FROM wafi_ledger WHERE user_id = 1) = (SELECT balance FROM wallets WHERE user_id = 1), 'registre = solde';
    ASSERT (SELECT expires_at > NOW() + INTERVAL '6 days' FROM shop_purchases WHERE user_id = 1), 'expiration';
END $$;

-- Requêtes telles qu'écrites dans le code : remboursement (deux fois), protège-série, achats à reprendre.
WITH p AS (UPDATE shop_purchases SET status = 'refunded' WHERE id = (SELECT max(id) FROM shop_purchases WHERE user_id = 1 AND name = 'Titre') AND status = 'active' RETURNING user_id, price, name)
SELECT m.* FROM p, LATERAL wafi_move(p.user_id, p.price, 'refund', 'Remboursement : ' || p.name) m;
WITH p AS (UPDATE shop_purchases SET status = 'refunded' WHERE id = (SELECT max(id) FROM shop_purchases WHERE user_id = 1 AND name = 'Titre') AND status = 'active' RETURNING user_id, price, name)
SELECT m.* FROM p, LATERAL wafi_move(p.user_id, p.price, 'refund', 'Remboursement : ' || p.name) m;
DO $$
DECLARE r RECORD; v_shield INTEGER;
BEGIN
    ASSERT (SELECT balance FROM wallets WHERE user_id = 1) = 150, 'remboursement unique';
    ASSERT (SELECT status FROM shop_purchases WHERE user_id = 1 AND name = 'Titre') = 'refunded', 'statut';
    INSERT INTO shop_items (id, kind, name, price) VALUES (901, 'streak_shield', 'Bouclier', 10);
    SELECT * INTO r FROM wafi_buy(1, 901); ASSERT r.status = 'bought', 'bouclier';
    FOR i IN 1..2 LOOP
        v_shield := NULL;
        UPDATE shop_purchases SET status = 'used' WHERE id = (SELECT id FROM shop_purchases
            WHERE user_id = 1 AND kind = 'streak_shield' AND status = 'active' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING id INTO v_shield;
        ASSERT (v_shield IS NOT NULL) = (i = 1), 'bouclier consomme une fois';
    END LOOP;
    PERFORM id, user_id, role_id FROM shop_purchases WHERE status = 'active' AND kind = 'role'
        AND NOT granted AND created_at < NOW() - INTERVAL '2 minutes' ORDER BY id;
    PERFORM 1 FROM shop_purchases WHERE user_id = 1 AND role_id = 5 AND status = 'active'
        AND id <> 0 AND (expires_at IS NULL OR expires_at > NOW());
    ASSERT (SELECT SUM(delta) FROM wafi_ledger WHERE user_id = 1) = (SELECT balance FROM wallets WHERE user_id = 1), 'registre = solde';
END $$;
SELECT 'wafi OK';

-- Portefeuille infini : achète sans solde, sans débit ni ligne au registre.
DO $$
DECLARE r RECORD; n INTEGER;
BEGIN
    INSERT INTO wallets (user_id, balance, infinite) VALUES (77, 0, TRUE);
    INSERT INTO shop_items (id, kind, name, price) VALUES (902, 'title', 'Luxe', 1000);
    SELECT * INTO r FROM wafi_buy(77, 902); ASSERT r.status = 'bought' AND r.new_balance = 0, 'achat infini';
    ASSERT (SELECT price FROM shop_purchases WHERE user_id = 77) = 0, 'prix nul, rien a rembourser';
    SELECT count(*) INTO n FROM wafi_ledger WHERE user_id = 77; ASSERT n = 0, 'aucun mouvement';
END $$;
SELECT 'infini OK';

-- Dons : transfert atomique, deux lignes au registre, plafonds d'envoi ET de réception, pas de solde négatif.
DO $$
DECLARE r RECORD;
BEGIN
    INSERT INTO wallets (user_id, balance) VALUES (201, 300), (202, 0), (203, 300);
    INSERT INTO wallets (user_id, balance, infinite) VALUES (204, 0, TRUE);
    SELECT * INTO r FROM wafi_give(201, 202, 60, 100); ASSERT r.status = 'sent' AND r.new_balance = 240, 'don';
    SELECT * INTO r FROM wafi_give(201, 203, 50, 100); ASSERT r.status = 'send_cap', 'plafond envoi';
    SELECT * INTO r FROM wafi_give(203, 202, 50, 100); ASSERT r.status = 'receive_cap', 'plafond reception';
    SELECT * INTO r FROM wafi_give(202, 201, 61, 100); ASSERT r.status = 'funds', 'solde';
    SELECT * INTO r FROM wafi_give(204, 201, 10, 100); ASSERT r.status = 'funds', 'l infini ne cree pas de pieces';
    SELECT * INTO r FROM wafi_give(201, 201, 10, 100); ASSERT r.status = 'invalid', 'a soi meme';
    SELECT * INTO r FROM wafi_give(201, 202, -5, 100); ASSERT r.status = 'invalid', 'montant negatif';
    ASSERT (SELECT sum(delta) FROM wafi_ledger WHERE kind = 'gift') = 0, 'conservation';
    ASSERT (SELECT count(*) FROM wafi_ledger WHERE kind = 'gift') = 2, 'deux lignes';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 202) = 60, 'recu';
    INSERT INTO shop_items (id, kind, name, price, duration_days) VALUES (903, 'xp_boost', 'B1', 10, 1), (904, 'xp_boost', 'B7', 20, 7);
    SELECT * INTO r FROM wafi_buy(201, 903); ASSERT r.status = 'bought', 'boost';
    SELECT * INTO r FROM wafi_buy(201, 904); ASSERT r.status = 'owned', 'un seul boost a la fois';
END $$;
SELECT 'dons OK';

-- Activité : XP au quart d'heure, pièces passives faibles et plafonnées.
DO $$
DECLARE r RECORD; i INTEGER; c INTEGER := 0;
BEGIN
    SELECT * INTO r FROM activity_grant(301, 'voice', 10, 500); ASSERT r.granted_xp = 0 AND r.coins = 0, '10 min : rien';
    SELECT * INTO r FROM activity_grant(301, 'voice', 5, 500); ASSERT r.granted_xp = 10 AND r.coins = 0, 'cumul 15 min';
    SELECT * INTO r FROM activity_grant(301, 'voice', 45, 500); ASSERT r.granted_xp = 30 AND r.coins = 1, '1 h = 40 XP, 1 piece';
    FOR i IN 1..90 LOOP
        SELECT * INTO r FROM activity_grant(302, 'message', 10, 5000); c := c + r.coins;
    END LOOP;
    ASSERT c = 2, 'messages : 2 pieces au plus';
    SELECT * INTO r FROM activity_grant(302, 'voice', 600, 5000); ASSERT r.coins = 3, 'passif : 5 par jour';
    SELECT * INTO r FROM activity_grant(301, 'voice', 6000, 500); ASSERT r.granted_xp = 460, 'plafond XP';
    SELECT * INTO r FROM activity_grant(301, 'message', 10, 500); ASSERT r.granted_xp = 0, 'plafond atteint';
END $$;
SELECT 'plafonds OK';

-- Bumps, plafonds jour et semaine, quêtes hors plafonds, tirage par difficulté.
DO $$
DECLARE r RECORD; n INTEGER; v_quest INTEGER;
BEGIN
    SELECT * INTO r FROM wafi_move(401, 5, 'bump', 'b', NULL, 60); ASSERT r.applied = 5, 'bump 1';
    SELECT * INTO r FROM wafi_move(401, 5, 'bump', 'b', NULL, 60); ASSERT r.applied = 5, 'bump 2';
    SELECT * INTO r FROM wafi_move(401, 5, 'bump', 'b', NULL, 60); ASSERT r.applied = 0, '3e bump non paye';
    SELECT * INTO r FROM wafi_move(401, 80, 'earn', 'e', NULL, 60); ASSERT r.applied = 50, '60 par jour';
    INSERT INTO wallets (user_id) VALUES (402);
    INSERT INTO wafi_ledger (user_id, delta, kind, reason, created_at) VALUES (402, 298, 'earn', 'semaine',
        date_trunc('week', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris');
    SELECT * INTO r FROM wafi_move(402, 5, 'earn', 'e', NULL, 600); ASSERT r.applied = 2, '300 par semaine';

    ASSERT quest_deploy('daily', CURRENT_DATE, CURRENT_DATE) = 3, 'une quete du jour par difficulte';
    ASSERT quest_deploy('weekly', CURRENT_DATE, CURRENT_DATE + 6) = 3, 'une quete de semaine par difficulte';
    ASSERT (SELECT count(*) FROM weekly_quests WHERE is_active AND period = 'daily') = 3, 'les deux coexistent';
    INSERT INTO user_voice_data (user_id, username) VALUES (401, 't') ON CONFLICT DO NOTHING;
    SELECT id INTO v_quest FROM weekly_quests WHERE is_active AND period = 'daily' AND difficulty = 'hard';
    INSERT INTO user_quest_progress (user_id, quest_id, progress_value, completed) VALUES (401, v_quest, 999, TRUE);
    SELECT balance INTO n FROM wallets WHERE user_id = 401;
    UPDATE user_quest_progress SET xp_claimed = TRUE WHERE user_id = 401 AND quest_id = v_quest;
    UPDATE user_quest_progress SET xp_claimed = TRUE WHERE user_id = 401 AND quest_id = v_quest;
    ASSERT (SELECT balance FROM wallets WHERE user_id = 401) = n + 10, 'quete difficile : 10, une fois, hors plafond';
    UPDATE quest_templates SET is_enabled = FALSE WHERE period = 'daily';
    ASSERT quest_deploy('daily', CURRENT_DATE, CURRENT_DATE) = 0, 'aucun modele';
    ASSERT (SELECT count(*) FROM weekly_quests WHERE is_active AND period = 'daily') = 0, 'rien de perime ne reste payable';
    UPDATE quest_templates SET is_enabled = TRUE WHERE period = 'daily';
END $$;
SELECT 'quetes OK';

-- Tombola et paris : une seule résolution, solde réel, aucune pièce créée.
DO $$
DECLARE r RECORD; v_bet INTEGER; v_raffle INTEGER; v_before BIGINT; v_after BIGINT;
BEGIN
    INSERT INTO wallets (user_id, balance, infinite) VALUES (501, 100, FALSE), (502, 100, FALSE), (503, 100, FALSE), (504, 0, TRUE), (505, 100, FALSE);
    SELECT SUM(balance) INTO v_before FROM wallets WHERE user_id BETWEEN 501 AND 505;
    INSERT INTO wafi_events (kind, title, options, max_per_user, closes_at, created_by, channel_id)
        VALUES ('bet', 'P', ARRAY['a','b','c'], 50, NOW() + INTERVAL '1 hour', 505, 1) RETURNING id INTO v_bet;
    ASSERT (SELECT status FROM wafi_stake(505, v_bet, 0, 5)) = 'creator', 'createur';
    ASSERT (SELECT status FROM wafi_stake(504, v_bet, 0, 5)) = 'funds', 'infini sans solde';
    ASSERT (SELECT status FROM wafi_stake(501, v_bet, 7, 5)) = 'invalid', 'choix';
    ASSERT (SELECT status FROM wafi_stake(501, v_bet, 0, 10)) = 'ok', 'mise';
    ASSERT (SELECT status FROM wafi_stake(501, v_bet, 1, 5)) = 'other_choice', 'un seul choix';
    ASSERT (SELECT status FROM wafi_stake(501, v_bet, 0, 45)) = 'max', 'maximum';
    ASSERT (SELECT status FROM wafi_stake(502, v_bet, 0, 20)) = 'ok', 'mise 2';
    ASSERT (SELECT status FROM wafi_stake(503, v_bet, 1, 13)) = 'ok', 'mise 3';
    ASSERT wafi_settle(v_bet, 501, 0) = 'staked' AND wafi_cancel(v_bet, 501) = 'staked', 'juge et partie';
    ASSERT wafi_settle(v_bet, 505, 9) = 'invalid', 'resultat inconnu';
    ASSERT wafi_settle(v_bet, 505, 0) = 'done', 'resultat';
    ASSERT wafi_settle(v_bet, 505, 0) = 'closed' AND wafi_cancel(v_bet, 505) = 'closed', 'une seule fois';
    -- pot 43, parts 10 et 20 sur 30 : 14 et 28, reste 1 détruit.
    ASSERT (SELECT balance FROM wallets WHERE user_id = 501) = 104, 'part 1';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 502) = 108, 'part 2';
    SELECT SUM(balance) INTO v_after FROM wallets WHERE user_id BETWEEN 501 AND 505;
    ASSERT v_after = v_before - 1, 'aucune piece creee';

    INSERT INTO wafi_events (kind, title, options, max_per_user, closes_at, created_by, channel_id)
        VALUES ('bet', 'Q', ARRAY['a','b'], 50, NOW() + INTERVAL '1 hour', 505, 1) RETURNING id INTO v_bet;
    PERFORM wafi_stake(501, v_bet, 0, 10);
    ASSERT wafi_settle(v_bet, 505, 1) = 'refunded', 'aucun gagnant';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 501) = 104, 'mise rendue';
    INSERT INTO wafi_events (kind, title, options, max_per_user, closes_at, created_by, channel_id)
        VALUES ('bet', 'R', ARRAY['a','b'], 50, NOW() - INTERVAL '1 minute', 505, 1) RETURNING id INTO v_bet;
    ASSERT (SELECT status FROM wafi_stake(501, v_bet, 0, 1)) = 'closed', 'apres cloture';

    SELECT SUM(balance) INTO v_before FROM wallets WHERE user_id BETWEEN 501 AND 505;
    INSERT INTO wafi_events (kind, title, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'T', 5, 3, NOW() + INTERVAL '1 hour', 505, 1) RETURNING id INTO v_raffle;
    ASSERT (SELECT status FROM wafi_stake(501, v_raffle, 0, 2)) = 'ok', 'billets';
    ASSERT (SELECT status FROM wafi_stake(501, v_raffle, 0, 2)) = 'max', 'billets max';
    ASSERT (SELECT status FROM wafi_stake(502, v_raffle, 0, 1)) = 'ok', 'billets 2';
    ASSERT wafi_settle(v_raffle, 501) = 'staked', 'tirage par un porteur de billets';
    ASSERT wafi_settle(v_raffle) = 'done', 'tirage';
    ASSERT wafi_settle(v_raffle) = 'closed', 'tirage unique';
    ASSERT (SELECT winner_id IN (501, 502) AND pot = 15 FROM wafi_events WHERE id = v_raffle), 'gagnant';
    SELECT SUM(balance) INTO v_after FROM wallets WHERE user_id BETWEEN 501 AND 505;
    ASSERT v_after = v_before, 'pot reverse en entier';

    INSERT INTO shop_items (id, kind, name, price, duration_days) VALUES (950, 'title', 'Lot', 40, 7);
    INSERT INTO wafi_events (kind, title, item_id, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'U', 950, 5, 1, NOW() + INTERVAL '1 hour', 505, 1) RETURNING id INTO v_raffle;
    PERFORM wafi_stake(503, v_raffle, 0, 1);
    ASSERT wafi_settle(v_raffle) = 'done', 'tirage article';
    ASSERT (SELECT count(*) FROM shop_purchases WHERE user_id = 503 AND item_id = 950 AND price = 0 AND status = 'active') = 1, 'article remis';
    INSERT INTO wafi_events (kind, title, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'V', 5, 1, NOW() + INTERVAL '1 hour', 505, 1) RETURNING id INTO v_raffle;
    PERFORM wafi_stake(503, v_raffle, 0, 1);
    ASSERT wafi_cancel(v_raffle) = 'cancelled', 'annulation';
    ASSERT wafi_cancel(v_raffle) = 'closed', 'annulation unique';
    -- Lot déjà possédé : sa valeur bornée au pot (aucune pièce créée).
    SELECT balance INTO v_before FROM wallets WHERE user_id = 503;
    INSERT INTO wafi_events (kind, title, item_id, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'X', 950, 5, 1, NOW() + INTERVAL '1 hour', 505, 1) RETURNING id INTO v_raffle;
    PERFORM wafi_stake(503, v_raffle, 0, 1);
    ASSERT wafi_settle(v_raffle) = 'done', 'tirage deja possede';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 503) = v_before, 'compensation bornee au pot';
    INSERT INTO wafi_events (kind, title, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'W', 1, NOW(), 505, 1) RETURNING id INTO v_raffle;
    ASSERT wafi_settle(v_raffle) = 'empty', 'personne';
    ASSERT (SELECT SUM(delta) FROM wafi_ledger WHERE user_id = 501) = (SELECT balance - 100 FROM wallets WHERE user_id = 501), 'registre = mouvements';
END $$;
SELECT 'paris OK';

-- Quêtes : un seul paiement (XP et pièces) par membre et par (period, week_start, difficulty), même après redéploiement.
DO $$
DECLARE
    v_q INTEGER; v_n INTEGER; v_coins INTEGER;
BEGIN
    INSERT INTO user_voice_data (user_id, username) VALUES (7700, 'q1'), (7701, 'q2') ON CONFLICT DO NOTHING;
    PERFORM quest_deploy('daily', DATE '2031-01-06', DATE '2031-01-06');
    SELECT id INTO v_q FROM weekly_quests WHERE is_active AND period = 'daily' AND difficulty = 'easy';
    INSERT INTO user_quest_progress (user_id, quest_id, completed) VALUES (7700, v_q, TRUE);
    UPDATE user_quest_progress SET xp_claimed = TRUE WHERE user_id = 7700 AND quest_id = v_q;
    GET DIAGNOSTICS v_n = ROW_COUNT; ASSERT v_n = 1, 'premier paiement';
    SELECT balance INTO v_coins FROM wallets WHERE user_id = 7700; ASSERT v_coins = 3, 'pieces de quete';

    PERFORM quest_deploy('daily', DATE '2031-01-06', DATE '2031-01-06');  -- redéploiement forcé
    SELECT id INTO v_q FROM weekly_quests WHERE is_active AND period = 'daily' AND difficulty = 'easy';
    INSERT INTO user_quest_progress (user_id, quest_id, completed) VALUES (7700, v_q, TRUE), (7701, v_q, TRUE);
    UPDATE user_quest_progress SET xp_claimed = TRUE WHERE user_id = 7700 AND quest_id = v_q;
    GET DIAGNOSTICS v_n = ROW_COUNT; ASSERT v_n = 0, 'redeploiement : aucun versement XP';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 7700) = 3, 'redeploiement : aucune piece';
    UPDATE user_quest_progress SET xp_claimed = TRUE WHERE user_id = 7701 AND quest_id = v_q;
    GET DIAGNOSTICS v_n = ROW_COUNT; ASSERT v_n = 1, 'autre membre paye';

    PERFORM quest_deploy('daily', DATE '2031-01-07', DATE '2031-01-07');  -- lendemain
    SELECT id INTO v_q FROM weekly_quests WHERE is_active AND period = 'daily' AND difficulty = 'easy';
    INSERT INTO user_quest_progress (user_id, quest_id, completed) VALUES (7700, v_q, TRUE);
    UPDATE user_quest_progress SET xp_claimed = TRUE WHERE user_id = 7700 AND quest_id = v_q;
    GET DIAGNOSTICS v_n = ROW_COUNT; ASSERT v_n = 1, 'lendemain paye';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 7700) = 6, 'lendemain : pieces';

    -- Même date, autre période : payé. Deux hebdos de même clé réclamées d'un seul coup : une seule.
    FOR i IN 1..2 LOOP
        PERFORM quest_deploy('weekly', DATE '2031-01-06', DATE '2031-01-12');
        SELECT id INTO v_q FROM weekly_quests WHERE is_active AND period = 'weekly' AND difficulty = 'easy';
        INSERT INTO user_quest_progress (user_id, quest_id, completed) VALUES (7700, v_q, TRUE);
    END LOOP;
    UPDATE user_quest_progress SET xp_claimed = TRUE WHERE user_id = 7700 AND completed AND NOT xp_claimed
        AND quest_id IN (SELECT id FROM weekly_quests WHERE period = 'weekly');
    GET DIAGNOSTICS v_n = ROW_COUNT; ASSERT v_n = 1, 'une seule hebdo payee';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 7700) = 9, 'hebdo : pieces une fois';
END $$;
-- Rattrapage (requête de QuestManager.pending_users) : les quêtes non payables ne reviennent pas.
DO $$
BEGIN
    ASSERT NOT EXISTS (SELECT DISTINCT p.user_id FROM user_quest_progress p
            JOIN weekly_quests q ON q.id = p.quest_id
            WHERE p.completed = TRUE AND p.xp_claimed = FALSE AND p.user_id IN (7700, 7701)
              AND NOT EXISTS (SELECT 1 FROM quest_payouts d WHERE d.user_id = p.user_id AND d.period = q.period
                              AND d.week_start = q.week_start AND d.difficulty = q.difficulty)), 'rattrapage';
END $$;
SELECT 'quetes sans double paiement OK';

-- Correctifs des tombolas (044).
DO $$
DECLARE v_id INTEGER; v_item INTEGER; v_exp TIMESTAMPTZ; v_before BIGINT; v_after BIGINT;
BEGIN
    INSERT INTO wallets (user_id, balance) VALUES (601, 100), (602, 100);
    INSERT INTO shop_items (id, kind, name, price, duration_days) VALUES
        (960, 'title', 'Reserve', 40, 7), (961, 'xp_boost', 'Boost A', 40, 2), (962, 'xp_boost', 'Boost B', 40, 3);
    INSERT INTO shop_items (id, kind, name, price, role_id, duration_days) VALUES (963, 'role', 'Role lot', 40, 4242, 7);

    -- Article d'une tombola ouverte : suppression refusée ; possible une fois la tombola finie.
    INSERT INTO wafi_events (kind, title, item_id, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'D', 960, 5, 3, NOW() - INTERVAL '1 minute', 605, 1) RETURNING id INTO v_id;
    BEGIN
        DELETE FROM shop_items WHERE id = 960;
        ASSERT FALSE, 'suppression acceptee';
    EXCEPTION WHEN restrict_violation THEN NULL;
    END;
    ASSERT (SELECT item_id FROM wafi_events WHERE id = v_id) = 960, 'lot conserve';
    PERFORM wafi_cancel(v_id);
    DELETE FROM shop_items WHERE id = 960;

    -- Annulation par un porteur de billets : refusée ; sans acteur (automatique) : remboursée.
    INSERT INTO wafi_events (kind, title, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'E', 5, 3, NOW() + INTERVAL '1 hour', 605, 1) RETURNING id INTO v_id;
    ASSERT (SELECT status FROM wafi_stake(601, v_id, 0, 1)) = 'ok', 'billet';
    ASSERT wafi_cancel(v_id, 601) = 'staked', 'annulation par un porteur';
    ASSERT (SELECT status = 'open' FROM wafi_events WHERE id = v_id), 'toujours ouverte';
    ASSERT wafi_cancel(v_id) = 'cancelled', 'annulation automatique';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 601) = 100, 'rembourse';

    -- Boost gagné pendant un boost actif : prolongé (autre article, puis même article).
    SELECT SUM(balance) INTO v_before FROM wallets;
    FOREACH v_item IN ARRAY ARRAY[961, 962, 961] LOOP
        INSERT INTO wafi_events (kind, title, item_id, ticket_price, max_per_user, closes_at, created_by, channel_id)
            VALUES ('raffle', 'F', v_item, 5, 1, NOW() + INTERVAL '1 hour', 605, 1) RETURNING id INTO v_id;
        PERFORM wafi_stake(602, v_id, 0, 1);
        ASSERT wafi_settle(v_id) = 'done', 'tirage boost';
    END LOOP;
    ASSERT (SELECT count(*) FROM shop_purchases WHERE user_id = 602 AND kind = 'xp_boost' AND status = 'active') = 1, 'un seul boost';
    SELECT expires_at INTO v_exp FROM shop_purchases WHERE user_id = 602 AND kind = 'xp_boost';
    ASSERT v_exp = NOW() + INTERVAL '7 days', 'durees cumulees 2 + 3 + 2';
    SELECT SUM(balance) INTO v_after FROM wallets;
    ASSERT v_after = v_before - 15, 'aucune piece creee';
    -- Boost échu mais pas encore marqué : repart de maintenant.
    UPDATE shop_purchases SET expires_at = NOW() - INTERVAL '1 day' WHERE user_id = 602;
    INSERT INTO wafi_events (kind, title, item_id, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'G', 961, 5, 1, NOW() + INTERVAL '1 hour', 605, 1) RETURNING id INTO v_id;
    PERFORM wafi_stake(602, v_id, 0, 1);
    ASSERT wafi_settle(v_id) = 'done', 'tirage boost echu';
    ASSERT (SELECT expires_at = NOW() + INTERVAL '2 days' FROM shop_purchases WHERE user_id = 602), 'repart de maintenant';

    -- Un lot est marqué comme tel, pour que le bot ne retire jamais un rôle déjà détenu.
    INSERT INTO wafi_events (kind, title, item_id, ticket_price, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 'H', 963, 5, 1, NOW() + INTERVAL '1 hour', 605, 1) RETURNING id INTO v_id;
    PERFORM wafi_stake(601, v_id, 0, 1);
    ASSERT wafi_settle(v_id) = 'done', 'tirage role';
    ASSERT (SELECT prize AND price = 5 AND NOT granted AND NOT grant_started
            FROM shop_purchases WHERE user_id = 601 AND item_id = 963), 'lot marque';
END $$;
SELECT 'correctifs tombolas OK';

-- Rappel 48 h avant la fin d'un rôle loué : même condition que shop.remind_expiring.
DO $$
DECLARE
    v_ids BIGINT[];
BEGIN
    INSERT INTO shop_purchases (user_id, kind, name, price, role_id, granted, created_at, expires_at, reminded_for) VALUES
        (701, 'role', 'bientot', 1, 1, TRUE, NOW() - INTERVAL '29 days', NOW() + INTERVAL '1 day', NULL),
        (702, 'role', 'deja', 1, 1, TRUE, NOW() - INTERVAL '29 days', NOW() + INTERVAL '1 day', NOW() + INTERVAL '1 day'),
        (703, 'role', 'prolonge', 1, 1, TRUE, NOW() - INTERVAL '29 days', NOW() + INTERVAL '1 day', NOW() - INTERVAL '5 days'),
        (704, 'role', 'court', 1, 1, TRUE, NOW() - INTERVAL '1 day', NOW() + INTERVAL '1 day', NULL),
        (705, 'role', 'loin', 1, 1, TRUE, NOW(), NOW() + INTERVAL '30 days', NULL),
        (706, 'role', 'lot de 2 jours', 1, 1, TRUE, NOW() - INTERVAL '3 minutes', NOW() + INTERVAL '2 days', NULL);
    WITH r AS (
        UPDATE shop_purchases SET reminded_for = expires_at WHERE kind = 'role' AND status = 'active' AND granted
        AND expires_at > NOW() AND expires_at <= NOW() + INTERVAL '48 hours'
        AND expires_at - created_at > INTERVAL '49 hours' AND reminded_for IS DISTINCT FROM expires_at
        AND user_id BETWEEN 701 AND 706
        RETURNING user_id)
    SELECT array_agg(user_id ORDER BY user_id) INTO v_ids FROM r;
    ASSERT v_ids = ARRAY[701, 703]::BIGINT[], 'rappels attendus';
END $$;
SELECT 'rappel de role OK';

-- Publicités : débit, une seule en attente, refus remboursé une fois, délai de 14 jours.
DO $$
DECLARE r RECORD;
BEGIN
    PERFORM wafi_move(801, 1200, 'staff', 'x');
    SELECT * INTO r FROM ad_submit(801, 'Une annonce', NULL, 500); ASSERT r.status = 'ok' AND r.new_balance = 700, 'depot';
    ASSERT (SELECT status FROM ad_submit(801, 'Une autre', NULL, 500)) = 'pending', 'une seule en attente';
    ASSERT ad_reject(r.ad_id, 1), 'refus';
    ASSERT NOT ad_reject(r.ad_id, 1), 'pas de double remboursement';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 801) = 1200, 'rembourse';
    SELECT * INTO r FROM ad_submit(801, 'Une annonce', NULL, 500);
    UPDATE ad_requests SET status = 'published', decided_at = NOW() WHERE id = r.ad_id;
    ASSERT (SELECT status FROM ad_submit(801, 'Encore', NULL, 500)) = 'cooldown', 'delai';
    UPDATE ad_requests SET decided_at = NOW() - INTERVAL '13 days' WHERE id = r.ad_id;
    ASSERT (SELECT status FROM ad_submit(801, 'Trop tot', NULL, 500)) = 'cooldown', 'toujours bloque a 13 jours';
    UPDATE ad_requests SET status = 'publishing' WHERE id = r.ad_id;
    ASSERT (SELECT status FROM ad_submit(801, 'Pendant', NULL, 500)) = 'pending', 'envoi en cours';
    UPDATE ad_requests SET status = 'published' WHERE id = r.ad_id;
    ASSERT (SELECT status FROM ad_submit(802, 'Sans argent', NULL, 500)) = 'funds', 'solde';
    ASSERT (SELECT SUM(delta) FROM wafi_ledger WHERE user_id = 801) = (SELECT balance FROM wallets WHERE user_id = 801), 'registre';
END $$;
SELECT 'publicites OK';
