-- Anniversaires : fonctions SQL, sur une base jetable ; tout est annulé à la fin.
BEGIN;
DO $$
DECLARE r RECORD;
BEGIN
    SELECT * INTO r FROM birthday_set(9601, 31, 4); ASSERT r.status = 'invalid', '31/04';
    SELECT * INTO r FROM birthday_set(9601, 30, 2); ASSERT r.status = 'invalid', '30/02';
    SELECT * INTO r FROM birthday_set(9601, 1, 13); ASSERT r.status = 'invalid', 'mois 13';
    SELECT * INTO r FROM birthday_set(9601, 0, 1); ASSERT r.status = 'invalid', 'jour 0';
    SELECT * INTO r FROM birthday_set(9601, 29, 2); ASSERT r.status = 'ok', '29/02';
    SELECT * INTO r FROM birthday_set(9601, 29, 2); ASSERT r.status = 'unchanged', 'meme date';
    SELECT * INTO r FROM birthday_set(9601, 1, 3); ASSERT r.status = 'too_soon', 'trop tot';
    ASSERT r.next_change = now() + INTERVAL '30 days', 'prochain changement';
    ASSERT (SELECT day = 29 AND month = 2 FROM birthdays WHERE user_id = 9601), 'inchangee';
    DELETE FROM birthdays WHERE user_id = 9601;
    SELECT * INTO r FROM birthday_set(9601, 2, 3); ASSERT r.status = 'too_soon', 'retirer puis definir';
    ASSERT NOT EXISTS (SELECT 1 FROM birthdays WHERE user_id = 9601), 'rien de reinsere';
    UPDATE birthday_changes SET changed_at = changed_at - INTERVAL '31 days' WHERE user_id = 9601;
    SELECT * INTO r FROM birthday_set(9601, 1, 3); ASSERT r.status = 'ok', 'apres 31 jours';
    ASSERT (SELECT day = 1 AND month = 3 AND updated_at = now() FROM birthdays WHERE user_id = 9601), 'modifiee';

    SELECT * INTO r FROM birthday_gift(9601, 2026); ASSERT r.status = 'paid' AND r.amount = 100, 'cadeau';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 9601) = 100, 'solde 100';
    SELECT * INTO r FROM birthday_gift(9601, 2026); ASSERT r.status = 'already' AND r.amount = 100, 'une fois par an';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 9601) = 100, 'solde inchange';
    SELECT * INTO r FROM birthday_gift(9601, 2027); ASSERT r.status = 'paid', 'annee suivante';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 9601) = 200, 'solde 200';
    ASSERT (SELECT SUM(delta) FROM wafi_ledger WHERE user_id = 9601 AND kind = 'birthday') = 200, 'registre';

    INSERT INTO wallets (user_id, balance, infinite) VALUES (9602, 7, TRUE);
    SELECT * INTO r FROM birthday_gift(9602, 2026); ASSERT r.status = 'paid' AND r.amount = 0, 'infini';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 9602) = 7, 'infini : solde inchange';
    ASSERT NOT EXISTS (SELECT 1 FROM wafi_ledger WHERE user_id = 9602), 'infini : aucune ecriture';
    SELECT * INTO r FROM birthday_gift(9602, 2026); ASSERT r.status = 'already' AND r.amount = 0, 'infini une fois';

    INSERT INTO wallets (user_id, balance) VALUES (9603, 300);
    INSERT INTO wafi_ledger (user_id, delta, kind, reason) VALUES (9603, 300, 'earn', 'plafond');
    SELECT * INTO r FROM birthday_gift(9603, 2026); ASSERT r.amount = 100, 'hors plafonds';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 9603) = 400, 'hors plafonds : solde';
END $$;
ROLLBACK;
SELECT 'anniversaires OK';
