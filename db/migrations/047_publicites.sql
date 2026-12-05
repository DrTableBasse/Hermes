-- Publicités payantes en pièces : débit au dépôt, remboursement au refus.
CREATE TABLE IF NOT EXISTS ad_config (
    id                BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    channel_id        BIGINT NOT NULL,
    review_channel_id BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS ad_requests (
    id         SERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    body       VARCHAR(500) NOT NULL,
    link       VARCHAR(200),
    price      INTEGER NOT NULL CHECK (price >= 0),
    status     VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'publishing', 'published', 'rejected')),
    decided_by BIGINT,
    decided_at TIMESTAMPTZ,
    message_id BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- Une seule demande en attente par membre.
CREATE UNIQUE INDEX IF NOT EXISTS idx_ad_requests_pending ON ad_requests (user_id) WHERE status IN ('pending', 'publishing');

-- Statuts : ok, pending, cooldown (une publication tous les 14 jours), funds.
CREATE OR REPLACE FUNCTION ad_submit(p_user BIGINT, p_body TEXT, p_link TEXT, p_price INTEGER)
RETURNS TABLE (status TEXT, ad_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
    v_id      INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    -- Le verrou du portefeuille sérialise deux dépôts simultanés.
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF EXISTS (SELECT 1 FROM ad_requests a WHERE a.user_id = p_user AND a.status IN ('pending', 'publishing')) THEN
        RETURN QUERY SELECT 'pending'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM ad_requests a WHERE a.user_id = p_user AND a.status = 'published'
               AND a.decided_at > NOW() - INTERVAL '14 days') THEN
        RETURN QUERY SELECT 'cooldown'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE p_price END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason) VALUES (p_user, -v_price, 'purchase', 'Publicité');
    END IF;
    INSERT INTO ad_requests (user_id, body, link, price) VALUES (p_user, p_body, p_link, v_price) RETURNING id INTO v_id;
    RETURN QUERY SELECT 'ok'::TEXT, v_id, v_balance - v_price;
END $$;

-- Refuse et rembourse en une fois ; FALSE si la demande n'était plus en attente.
CREATE OR REPLACE FUNCTION ad_reject(p_id INTEGER, p_actor BIGINT DEFAULT NULL) RETURNS BOOLEAN LANGUAGE plpgsql AS $$
DECLARE v_ad ad_requests%ROWTYPE;
BEGIN
    UPDATE ad_requests a SET status = 'rejected', decided_by = p_actor, decided_at = NOW()
        WHERE a.id = p_id AND a.status = 'pending' RETURNING * INTO v_ad;
    IF NOT FOUND THEN RETURN FALSE; END IF;
    IF v_ad.price > 0 THEN
        PERFORM wafi_move(v_ad.user_id, v_ad.price, 'refund', 'Remboursement : publicité');
    END IF;
    RETURN TRUE;
END $$;
