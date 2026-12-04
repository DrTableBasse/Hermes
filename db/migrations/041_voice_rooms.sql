-- Salons vocaux loués. Seules voice_rent, voice_renew et voice_refund déplacent des pièces.
ALTER TABLE shop_items DROP CONSTRAINT IF EXISTS shop_items_kind_check;
ALTER TABLE shop_items ADD CONSTRAINT shop_items_kind_check
    CHECK (kind IN ('role', 'title', 'streak_shield', 'xp_boost', 'voice_room'));
CREATE UNIQUE INDEX IF NOT EXISTS idx_shop_items_voice_room ON shop_items (kind) WHERE kind = 'voice_room';
INSERT INTO shop_items (kind, name, description, price, duration_days)
SELECT 'voice_room', 'Salon vocal personnel', 'Ton salon vocal pendant une semaine, renouvelable.', 50, 7
WHERE NOT EXISTS (SELECT 1 FROM shop_items WHERE kind = 'voice_room');

CREATE TABLE IF NOT EXISTS voice_rentals (
    id                 SERIAL PRIMARY KEY,
    user_id            BIGINT NOT NULL,
    item_id            INTEGER REFERENCES shop_items(id) ON DELETE SET NULL,
    paid               INTEGER NOT NULL DEFAULT 0,
    channel_id         BIGINT,
    control_message_id BIGINT,
    status             VARCHAR(8) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'ended')),
    end_reason         TEXT,
    expires_at         TIMESTAMPTZ NOT NULL,
    abandoned          BOOLEAN NOT NULL DEFAULT FALSE,
    reminded_48        BOOLEAN NOT NULL DEFAULT FALSE,
    reminded_24        BOOLEAN NOT NULL DEFAULT FALSE,
    reminded_2         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at           TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_voice_rentals_one_open ON voice_rentals (user_id) WHERE status <> 'ended';

CREATE TABLE IF NOT EXISTS voice_rental_bans (
    user_id    BIGINT PRIMARY KEY,
    banned_by  TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS voice_room_config (
    id          BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    category_id BIGINT,
    max_active  INTEGER NOT NULL DEFAULT 10 CHECK (max_active BETWEEN 0 AND 50)
);
INSERT INTO voice_room_config (id) VALUES (TRUE) ON CONFLICT (id) DO NOTHING;
CREATE TABLE IF NOT EXISTS voice_rental_messages (
    message_id       BIGINT PRIMARY KEY,
    rental_id        INTEGER NOT NULL REFERENCES voice_rentals(id) ON DELETE CASCADE,
    author_id        BIGINT NOT NULL,
    author_name      TEXT NOT NULL,
    original_content TEXT NOT NULL,
    content          TEXT NOT NULL,
    attachments      JSONB NOT NULL DEFAULT '[]',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    edited_at        TIMESTAMPTZ,
    deleted_at       TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_voice_rental_messages ON voice_rental_messages (rental_id, message_id);

-- Un salon ne peut pas être le lot d'une tombola : il serait « gagné » sans être créé.
CREATE OR REPLACE FUNCTION voice_room_not_a_prize() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM shop_items i WHERE i.id = NEW.item_id AND i.kind = 'voice_room') THEN
        RAISE EXCEPTION 'Un salon vocal ne peut pas être un lot' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS wafi_events_no_voice_room ON wafi_events;
CREATE TRIGGER wafi_events_no_voice_room BEFORE INSERT OR UPDATE OF item_id ON wafi_events
    FOR EACH ROW EXECUTE FUNCTION voice_room_not_a_prize();

-- Statuts : rented, invalid, unavailable, banned, owned, full, funds.
CREATE OR REPLACE FUNCTION voice_rent(p_user BIGINT, p_item INTEGER, p_weeks INTEGER)
RETURNS TABLE (status TEXT, rental_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
    v_id      INTEGER;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('voice_rent'));  -- le plafond global se compte sous verrou
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF p_weeks IS NULL OR p_weeks < 1 OR p_weeks > 4 THEN
        RETURN QUERY SELECT 'invalid'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.kind = 'voice_room' AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM voice_rental_bans b WHERE b.user_id = p_user) THEN
        RETURN QUERY SELECT 'banned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM voice_rentals v WHERE v.user_id = p_user AND v.status <> 'ended') THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF (SELECT count(*) FROM voice_rentals v WHERE v.status <> 'ended')
       >= (SELECT c.max_active FROM voice_room_config c) THEN
        RETURN QUERY SELECT 'full'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price * p_weeks END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Location : ' || v_item.name);
    END IF;
    INSERT INTO voice_rentals (user_id, item_id, paid, expires_at)
    VALUES (p_user, v_item.id, v_price, NOW() + make_interval(days => 7 * p_weeks))
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'rented'::TEXT, v_id, v_balance - v_price;
END $$;

-- Statuts : renewed, invalid, not_found, banned, unavailable, too_far, funds.
CREATE OR REPLACE FUNCTION voice_renew(p_user BIGINT, p_rental INTEGER, p_weeks INTEGER)
RETURNS TABLE (status TEXT, new_balance INTEGER, new_expires_at TIMESTAMPTZ) LANGUAGE plpgsql AS $$
DECLARE
    v_rental  voice_rentals%ROWTYPE;
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
    v_until   TIMESTAMPTZ;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    -- Ordre des verrous partout : la location, puis le portefeuille.
    SELECT * INTO v_rental FROM voice_rentals v
        WHERE v.id = p_rental AND v.user_id = p_user AND v.status = 'active' AND v.expires_at > NOW() FOR UPDATE;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF p_weeks IS NULL OR p_weeks < 1 OR p_weeks > 4 THEN
        RETURN QUERY SELECT 'invalid'::TEXT, v_balance, NULL::TIMESTAMPTZ; RETURN;
    END IF;
    IF v_rental.id IS NULL THEN
        RETURN QUERY SELECT 'not_found'::TEXT, v_balance, NULL::TIMESTAMPTZ; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM voice_rental_bans b WHERE b.user_id = p_user) THEN
        RETURN QUERY SELECT 'banned'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    SELECT * INTO v_item FROM shop_items i WHERE i.kind = 'voice_room' AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    v_until := v_rental.expires_at + make_interval(days => 7 * p_weeks);
    IF v_until > NOW() + INTERVAL '28 days' THEN
        RETURN QUERY SELECT 'too_far'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price * p_weeks END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Renouvellement : ' || v_item.name);
    END IF;
    UPDATE voice_rentals v SET expires_at = v_until, paid = v.paid + v_price, abandoned = FALSE,
        reminded_48 = FALSE, reminded_24 = FALSE, reminded_2 = FALSE WHERE v.id = p_rental;
    RETURN QUERY SELECT 'renewed'::TEXT, v_balance - v_price, v_until;
END $$;

-- Salon débité mais jamais créé : la location se termine et le prix est rendu, une seule fois.
CREATE OR REPLACE FUNCTION voice_refund(p_rental INTEGER) RETURNS BOOLEAN LANGUAGE plpgsql AS $$
DECLARE
    v_rental voice_rentals%ROWTYPE;
BEGIN
    UPDATE voice_rentals v SET status = 'ended', end_reason = 'refunded', ended_at = NOW()
        WHERE v.id = p_rental AND v.status = 'pending' RETURNING * INTO v_rental;
    IF v_rental.id IS NULL THEN
        RETURN FALSE;
    END IF;
    IF v_rental.paid > 0 THEN
        PERFORM wafi_move(v_rental.user_id, v_rental.paid, 'refund', 'Remboursement : salon vocal');
    END IF;
    RETURN TRUE;
END $$;

-- wafi_buy (version 037) refuse le salon : il se loue, il ne s'achète pas.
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
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.enabled AND i.kind <> 'voice_room';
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
