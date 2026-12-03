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
SELECT 'wafi OK';
