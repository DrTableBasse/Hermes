-- Location de salons vocaux : fonctions SQL, sur une base jetable (après ci/test-wafi.sql).
DO $$
DECLARE r RECORD; item INTEGER; rid INTEGER; e TIMESTAMPTZ;
BEGIN
    SELECT id INTO item FROM shop_items WHERE kind = 'voice_room';
    ASSERT (SELECT price = 50 AND duration_days = 7 FROM shop_items WHERE id = item), 'article seme';
    PERFORM wafi_move(9501, 500, 'staff', 'x');
    SELECT * INTO r FROM wafi_buy(9501, item); ASSERT r.status = 'unavailable' AND r.new_balance = 500, 'wafi_buy refuse';
    SELECT * INTO r FROM voice_rent(9501, item, 0); ASSERT r.status = 'invalid', '0 semaine';
    SELECT * INTO r FROM voice_rent(9501, item, 5); ASSERT r.status = 'invalid', '5 semaines';
    SELECT * INTO r FROM voice_rent(9501, item, 1); ASSERT r.status = 'rented' AND r.new_balance = 450, 'location';
    rid := r.rental_id;
    SELECT expires_at INTO e FROM voice_rentals WHERE id = rid;
    ASSERT e > NOW() + INTERVAL '6 days' AND e <= NOW() + INTERVAL '7 days', 'echeance';
    SELECT * INTO r FROM voice_rent(9501, item, 1); ASSERT r.status = 'owned', 'un seul salon';
    UPDATE voice_rentals SET status = 'active', abandoned = TRUE, reminded_48 = TRUE WHERE id = rid;
    SELECT * INTO r FROM voice_renew(9501, rid, 1); ASSERT r.status = 'renewed' AND r.new_balance = 400, 'renouvellement';
    ASSERT r.new_expires_at = e + INTERVAL '7 days', 'temps restant conserve';
    ASSERT (SELECT NOT abandoned AND NOT reminded_48 FROM voice_rentals WHERE id = rid), 'rappels rearmes';
    SELECT * INTO r FROM voice_renew(9501, rid, 2); ASSERT r.status = 'renewed', '4 semaines';
    SELECT * INTO r FROM voice_renew(9501, rid, 1); ASSERT r.status = 'too_far' AND r.new_balance = 300, 'plafond 28 j';
    SELECT * INTO r FROM voice_renew(9502, rid, 1); ASSERT r.status = 'not_found', 'salon d autrui';

    PERFORM wafi_move(9502, 60, 'staff', 'x');
    UPDATE voice_room_config SET max_active = 1;
    SELECT * INTO r FROM voice_rent(9502, item, 1); ASSERT r.status = 'full' AND r.new_balance = 60, 'complet';
    UPDATE voice_room_config SET max_active = 10;
    INSERT INTO voice_rental_bans (user_id, banned_by) VALUES (9502, 'test');
    SELECT * INTO r FROM voice_rent(9502, item, 1); ASSERT r.status = 'banned', 'interdit';
    INSERT INTO voice_rental_bans (user_id, banned_by) VALUES (9501, 'test');
    SELECT * INTO r FROM voice_renew(9501, rid, 1); ASSERT r.status = 'banned', 'interdit au renouvellement';
    DELETE FROM voice_rental_bans;
    UPDATE shop_items SET enabled = FALSE WHERE id = item;
    SELECT * INTO r FROM voice_rent(9502, item, 1); ASSERT r.status = 'unavailable', 'desactive';
    UPDATE shop_items SET enabled = TRUE WHERE id = item;

    SELECT * INTO r FROM voice_rent(9502, item, 1); ASSERT r.status = 'rented', 'a rembourser';
    ASSERT voice_refund(r.rental_id), 'rembourse';
    ASSERT NOT voice_refund(r.rental_id), 'une seule fois';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 9502) = 60, 'solde rendu';
    ASSERT NOT voice_refund(rid), 'une location active ne se rembourse pas';

    INSERT INTO wallets (user_id, balance, infinite) VALUES (9503, 0, TRUE);
    SELECT * INTO r FROM voice_rent(9503, item, 1); ASSERT r.status = 'rented' AND r.new_balance = 0, 'infini';
    ASSERT (SELECT paid FROM voice_rentals WHERE id = r.rental_id) = 0, 'gratuit';
    ASSERT (SELECT SUM(delta) FROM wafi_ledger WHERE user_id = 9501) = 300, 'registre = solde';

    BEGIN
        INSERT INTO wafi_events (kind, title, item_id, max_per_user, closes_at, created_by, channel_id)
        VALUES ('raffle', 't', item, 1, NOW(), 1, 1);
        ASSERT FALSE, 'un salon ne peut pas etre un lot';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;
SELECT 'salons OK';
