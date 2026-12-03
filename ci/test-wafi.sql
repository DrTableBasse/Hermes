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

-- Vocal au quart d'heure cumulé, 5 pièces l'heure, plafond d'XP quotidien.
DO $$
DECLARE r RECORD;
BEGIN
    SELECT * INTO r FROM activity_grant(301, 'voice', 10, 500); ASSERT r.granted_xp = 0 AND r.coins = 0, '10 min : rien';
    SELECT * INTO r FROM activity_grant(301, 'voice', 5, 500); ASSERT r.granted_xp = 10 AND r.coins = 1, 'cumul 15 min';
    SELECT * INTO r FROM activity_grant(301, 'voice', 45, 500); ASSERT r.granted_xp = 30 AND r.coins = 4, '1 h = 40 XP, 5 pieces';
    SELECT * INTO r FROM activity_grant(301, 'message', 10, 500); ASSERT r.granted_xp = 10 AND r.coins = 1, 'message';
    SELECT * INTO r FROM activity_grant(301, 'voice', 6000, 500); ASSERT r.granted_xp = 450, 'plafond XP';
    SELECT * INTO r FROM activity_grant(301, 'message', 10, 500); ASSERT r.granted_xp = 0, 'plafond atteint';
    ASSERT (SELECT xp FROM activity_daily WHERE user_id = 301) = 500, 'total du jour';
END $$;
SELECT 'plafonds OK';
