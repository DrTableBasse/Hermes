-- Boost d'XP (article) et dons entre membres.
ALTER TABLE shop_items DROP CONSTRAINT IF EXISTS shop_items_kind_check;
ALTER TABLE shop_items ADD CONSTRAINT shop_items_kind_check
    CHECK (kind IN ('role', 'title', 'streak_shield', 'xp_boost', 'voice_room'));  -- voice_room : 041, pour le rejeu

-- Achat atomique : statut 'bought', 'unavailable', 'owned' ou 'funds'.
CREATE OR REPLACE FUNCTION wafi_buy(p_user BIGINT, p_item INTEGER)
RETURNS TABLE (status TEXT, purchase_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_id      INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    -- Aussi par rôle : deux articles ne font pas payer deux fois le même.
    IF EXISTS (SELECT 1 FROM shop_purchases s WHERE s.user_id = p_user AND s.status = 'active'
               AND (s.item_id = p_item OR s.role_id = v_item.role_id
                    OR (v_item.kind = 'xp_boost' AND s.kind = 'xp_boost' AND s.expires_at > NOW()))) THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Achat : ' || v_item.name);
    END IF;
    INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at)
    VALUES (p_user, v_item.id, v_item.kind, v_item.name, v_price, v_item.role_id,
            CASE WHEN v_item.duration_days IS NULL THEN NULL
                 ELSE NOW() + make_interval(days => v_item.duration_days) END)
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'bought'::TEXT, v_id, v_balance - v_price;
END $$;

-- Don : une transaction, deux lignes 'gift'. Plafond quotidien (Paris) sur l'envoi ET la réception.
-- Les portefeuilles sont verrouillés dans l'ordre des identifiants (pas d'interblocage A→B / B→A).
CREATE OR REPLACE FUNCTION wafi_give(p_from BIGINT, p_to BIGINT, p_amount INTEGER, p_cap INTEGER)
RETURNS TABLE (status TEXT, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_since   TIMESTAMPTZ := date_trunc('day', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
    v_sent    INTEGER;
    v_got     INTEGER;
BEGIN
    IF p_from = p_to OR p_amount <= 0 THEN
        RETURN QUERY SELECT 'invalid'::TEXT, 0; RETURN;
    END IF;
    INSERT INTO wallets (user_id) VALUES (LEAST(p_from, p_to)), (GREATEST(p_from, p_to))
        ON CONFLICT (user_id) DO NOTHING;
    PERFORM 1 FROM wallets w WHERE w.user_id IN (p_from, p_to) ORDER BY w.user_id FOR UPDATE;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_from;
    IF v_balance < p_amount THEN
        RETURN QUERY SELECT 'funds'::TEXT, v_balance; RETURN;
    END IF;
    SELECT COALESCE(-SUM(l.delta), 0) INTO v_sent FROM wafi_ledger l
        WHERE l.user_id = p_from AND l.kind = 'gift' AND l.delta < 0 AND l.created_at >= v_since;
    IF v_sent + p_amount > p_cap THEN
        RETURN QUERY SELECT 'send_cap'::TEXT, v_balance; RETURN;
    END IF;
    SELECT COALESCE(SUM(l.delta), 0) INTO v_got FROM wafi_ledger l
        WHERE l.user_id = p_to AND l.kind = 'gift' AND l.delta > 0 AND l.created_at >= v_since;
    IF v_got + p_amount > p_cap THEN
        RETURN QUERY SELECT 'receive_cap'::TEXT, v_balance; RETURN;
    END IF;
    UPDATE wallets w SET balance = w.balance - p_amount WHERE w.user_id = p_from;
    UPDATE wallets w SET balance = w.balance + p_amount WHERE w.user_id = p_to;
    INSERT INTO wafi_ledger (user_id, delta, kind, reason) VALUES
        (p_from, -p_amount, 'gift', 'Don envoyé'), (p_to, p_amount, 'gift', 'Don reçu');
    RETURN QUERY SELECT 'sent'::TEXT, v_balance - p_amount;
END $$;
