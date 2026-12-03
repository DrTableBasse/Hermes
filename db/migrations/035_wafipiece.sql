-- Monnaie WafiPiece et boutique. Seuls wafi_move et wafi_buy modifient un solde.
CREATE TABLE IF NOT EXISTS wallets (
    user_id BIGINT PRIMARY KEY,
    balance INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0)
);

CREATE TABLE IF NOT EXISTS wafi_ledger (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    delta      INTEGER NOT NULL,
    kind       VARCHAR(16) NOT NULL,
    reason     TEXT NOT NULL,
    actor      VARCHAR(100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_wafi_ledger_user ON wafi_ledger (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS shop_items (
    id            SERIAL PRIMARY KEY,
    kind          VARCHAR(16) NOT NULL CHECK (kind IN ('role', 'title', 'streak_shield')),
    name          VARCHAR(60) NOT NULL,
    description   VARCHAR(200) NOT NULL DEFAULT '',
    price         INTEGER NOT NULL CHECK (price > 0),
    role_id       BIGINT,
    duration_days INTEGER CHECK (duration_days > 0),
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK ((kind = 'role') = (role_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS shop_purchases (
    id         SERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    item_id    INTEGER REFERENCES shop_items(id) ON DELETE SET NULL,
    kind       VARCHAR(16) NOT NULL,
    name       VARCHAR(60) NOT NULL,
    price      INTEGER NOT NULL,
    role_id    BIGINT,
    granted    BOOLEAN NOT NULL DEFAULT FALSE,
    status     VARCHAR(10) NOT NULL DEFAULT 'active'
               CHECK (status IN ('active', 'expired', 'used', 'refunded')),
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_shop_purchases_user ON shop_purchases (user_id, status);
-- Un même article ne peut être actif qu'une fois par membre (double clic, deux appareils).
CREATE UNIQUE INDEX IF NOT EXISTS idx_shop_purchases_one_active
    ON shop_purchases (user_id, item_id) WHERE status = 'active';

-- Mouvement atomique. kind 'earn' : plafonné à p_cap par jour (Paris). Retourne le montant appliqué
-- (0 si le plafond est atteint ou le solde insuffisant) et le solde.
CREATE OR REPLACE FUNCTION wafi_move(p_user BIGINT, p_delta INTEGER, p_kind TEXT, p_reason TEXT,
                                     p_actor TEXT DEFAULT NULL, p_cap INTEGER DEFAULT NULL)
RETURNS TABLE (applied INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_delta   INTEGER := p_delta;
    v_today   INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF p_kind = 'earn' AND p_cap IS NOT NULL THEN
        SELECT COALESCE(SUM(l.delta), 0) INTO v_today FROM wafi_ledger l
        WHERE l.user_id = p_user AND l.kind = 'earn'
          AND l.created_at >= date_trunc('day', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
        v_delta := GREATEST(LEAST(v_delta, p_cap - v_today), 0);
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

-- Achat atomique : statut 'bought', 'unavailable', 'owned' ou 'funds'.
CREATE OR REPLACE FUNCTION wafi_buy(p_user BIGINT, p_item INTEGER)
RETURNS TABLE (status TEXT, purchase_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_id      INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    -- Aussi par rôle : deux articles ne font pas payer deux fois le même.
    IF EXISTS (SELECT 1 FROM shop_purchases s WHERE s.user_id = p_user AND s.status = 'active'
               AND (s.item_id = p_item OR s.role_id = v_item.role_id)) THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_balance < v_item.price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    UPDATE wallets w SET balance = w.balance - v_item.price WHERE w.user_id = p_user;
    INSERT INTO wafi_ledger (user_id, delta, kind, reason)
    VALUES (p_user, -v_item.price, 'purchase', 'Achat : ' || v_item.name);
    INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at)
    VALUES (p_user, v_item.id, v_item.kind, v_item.name, v_item.price, v_item.role_id,
            CASE WHEN v_item.duration_days IS NULL THEN NULL
                 ELSE NOW() + make_interval(days => v_item.duration_days) END)
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'bought'::TEXT, v_id, v_balance - v_item.price;
END $$;
