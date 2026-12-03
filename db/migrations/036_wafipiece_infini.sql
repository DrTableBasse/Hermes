-- Portefeuille infini (rôle GroFlex) : achats gratuits. Le drapeau est tenu par le bot.
ALTER TABLE wallets ADD COLUMN IF NOT EXISTS infinite BOOLEAN NOT NULL DEFAULT FALSE;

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
               AND (s.item_id = p_item OR s.role_id = v_item.role_id)) THEN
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
