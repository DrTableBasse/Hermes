-- Tombolas et paris tenus par le staff. Pièces internes : rien ne s'achète ni ne se convertit.
CREATE TABLE IF NOT EXISTS wafi_events (
    id           SERIAL PRIMARY KEY,
    kind         VARCHAR(8) NOT NULL CHECK (kind IN ('raffle', 'bet')),
    title        VARCHAR(150) NOT NULL,
    options      TEXT[] NOT NULL DEFAULT '{}',
    item_id      INTEGER REFERENCES shop_items(id) ON DELETE SET NULL,
    ticket_price INTEGER NOT NULL DEFAULT 1 CHECK (ticket_price BETWEEN 1 AND 100),
    max_per_user INTEGER NOT NULL CHECK (max_per_user BETWEEN 1 AND 100),
    status       VARCHAR(10) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'cancelled')),
    closes_at    TIMESTAMPTZ NOT NULL,
    created_by   BIGINT NOT NULL,
    channel_id   BIGINT NOT NULL,
    message_id   BIGINT,
    winner_id    BIGINT,
    winning      INTEGER,
    pot          INTEGER NOT NULL DEFAULT 0,
    announced    BOOLEAN NOT NULL DEFAULT FALSE,
    closed_shown BOOLEAN NOT NULL DEFAULT FALSE  -- annonce d'un pari clos déjà mise à jour
);
CREATE TABLE IF NOT EXISTS wafi_stakes (
    event_id INTEGER NOT NULL REFERENCES wafi_events(id) ON DELETE CASCADE,
    user_id  BIGINT NOT NULL,
    choice   INTEGER NOT NULL DEFAULT 0,
    qty      INTEGER NOT NULL CHECK (qty > 0),   -- billets (tombola) ou pièces (pari)
    paid     INTEGER NOT NULL CHECK (paid > 0),  -- pièces débitées
    PRIMARY KEY (event_id, user_id)
);

-- Ordre des verrous partout : l'événement, puis les portefeuilles.
-- Le débit passe par wafi_move sur le solde réel : le portefeuille infini ne vaut pas ici.
CREATE OR REPLACE FUNCTION wafi_stake(p_user BIGINT, p_event INTEGER, p_choice INTEGER, p_qty INTEGER)
RETURNS TABLE (status TEXT, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_event wafi_events%ROWTYPE;
    v_stake wafi_stakes%ROWTYPE;
    v_cost  INTEGER;
    v_move  RECORD;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' OR v_event.closes_at <= NOW() THEN
        RETURN QUERY SELECT 'closed'::TEXT, 0; RETURN;
    END IF;
    IF p_qty IS NULL OR p_qty <= 0 OR p_qty > v_event.max_per_user
       OR (v_event.kind = 'bet' AND (p_choice < 0 OR p_choice >= cardinality(v_event.options))) THEN
        RETURN QUERY SELECT 'invalid'::TEXT, 0; RETURN;
    END IF;
    IF v_event.kind = 'bet' AND v_event.created_by = p_user THEN
        RETURN QUERY SELECT 'creator'::TEXT, 0; RETURN;
    END IF;
    SELECT * INTO v_stake FROM wafi_stakes s WHERE s.event_id = p_event AND s.user_id = p_user;
    IF FOUND AND v_event.kind = 'bet' AND v_stake.choice <> p_choice THEN
        RETURN QUERY SELECT 'other_choice'::TEXT, 0; RETURN;
    END IF;
    IF COALESCE(v_stake.qty, 0) + p_qty > v_event.max_per_user THEN
        RETURN QUERY SELECT 'max'::TEXT, 0; RETURN;
    END IF;
    v_cost := CASE WHEN v_event.kind = 'raffle' THEN p_qty * v_event.ticket_price ELSE p_qty END;
    SELECT * INTO v_move FROM wafi_move(p_user, -v_cost, 'stake',
        CASE WHEN v_event.kind = 'raffle' THEN 'Tombola : ' ELSE 'Pari : ' END || v_event.title);
    IF v_move.applied = 0 THEN
        RETURN QUERY SELECT 'funds'::TEXT, v_move.new_balance; RETURN;
    END IF;
    INSERT INTO wafi_stakes (event_id, user_id, choice, qty, paid)
    VALUES (p_event, p_user, CASE WHEN v_event.kind = 'bet' THEN p_choice ELSE 0 END, p_qty, v_cost)
    ON CONFLICT (event_id, user_id) DO UPDATE SET qty = wafi_stakes.qty + EXCLUDED.qty,
        paid = wafi_stakes.paid + EXCLUDED.paid;
    UPDATE wafi_events e SET pot = e.pot + v_cost WHERE e.id = p_event;
    RETURN QUERY SELECT 'ok'::TEXT, v_move.new_balance;
END $$;

CREATE OR REPLACE FUNCTION wafi_refund_event(p_event INTEGER, p_title TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE s RECORD;
BEGIN
    FOR s IN SELECT user_id, paid FROM wafi_stakes WHERE event_id = p_event ORDER BY user_id LOOP
        PERFORM wafi_move(s.user_id, s.paid, 'refund', 'Remboursement : ' || p_title);
    END LOOP;
END $$;

-- Annulation : statut 'cancelled', 'closed' (déjà réglé) ou 'staked' (le staff qui agit a misé sur ce pari).
CREATE OR REPLACE FUNCTION wafi_cancel(p_event INTEGER, p_actor BIGINT DEFAULT NULL) RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE v_event wafi_events%ROWTYPE;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' THEN RETURN 'closed'; END IF;
    IF v_event.kind = 'bet' AND EXISTS (SELECT 1 FROM wafi_stakes s WHERE s.event_id = p_event AND s.user_id = p_actor) THEN
        RETURN 'staked';
    END IF;
    PERFORM wafi_refund_event(p_event, v_event.title);
    UPDATE wafi_events e SET status = 'cancelled' WHERE e.id = p_event;
    RETURN 'cancelled';
END $$;

-- Tirage ou résultat, une seule fois, versements compris.
-- 'done', 'refunded' (pari sans gagnant), 'empty' (personne), 'closed', 'staked', 'invalid'.
CREATE OR REPLACE FUNCTION wafi_settle(p_event INTEGER, p_actor BIGINT DEFAULT NULL, p_choice INTEGER DEFAULT NULL)
RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE
    v_event   wafi_events%ROWTYPE;
    v_item    shop_items%ROWTYPE;
    v_total   BIGINT;
    v_pick    BIGINT;
    v_winner  BIGINT;
    s         RECORD;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' THEN RETURN 'closed'; END IF;
    IF v_event.kind = 'bet' THEN
        IF p_choice IS NULL OR p_choice < 0 OR p_choice >= cardinality(v_event.options) THEN RETURN 'invalid'; END IF;
        IF p_actor IS NULL OR EXISTS (SELECT 1 FROM wafi_stakes x WHERE x.event_id = p_event AND x.user_id = p_actor) THEN
            RETURN 'staked';
        END IF;
        SELECT COALESCE(SUM(qty), 0) INTO v_total FROM wafi_stakes WHERE event_id = p_event AND choice = p_choice;
        IF v_total = 0 THEN
            PERFORM wafi_refund_event(p_event, v_event.title);
            UPDATE wafi_events e SET status = 'done', winning = p_choice WHERE e.id = p_event;
            RETURN 'refunded';
        END IF;
        -- Au prorata, arrondi à l'inférieur : le reste disparaît, le pari ne crée jamais de pièces.
        FOR s IN SELECT user_id, qty FROM wafi_stakes WHERE event_id = p_event AND choice = p_choice ORDER BY user_id LOOP
            PERFORM wafi_move(s.user_id, (v_event.pot::BIGINT * s.qty / v_total)::INTEGER, 'win', 'Pari gagné : ' || v_event.title);
        END LOOP;
        UPDATE wafi_events e SET status = 'done', winning = p_choice WHERE e.id = p_event;
        RETURN 'done';
    END IF;
    -- Qui détient des billets ne choisit pas le moment du tirage (le tirage automatique n'a pas d'acteur).
    IF EXISTS (SELECT 1 FROM wafi_stakes x WHERE x.event_id = p_event AND x.user_id = p_actor) THEN
        RETURN 'staked';
    END IF;
    SELECT COALESCE(SUM(qty), 0) INTO v_total FROM wafi_stakes WHERE event_id = p_event;
    IF v_total = 0 THEN
        UPDATE wafi_events e SET status = 'cancelled' WHERE e.id = p_event;
        RETURN 'empty';
    END IF;
    v_pick := floor(random() * v_total)::BIGINT;  -- chaque billet a la même chance
    SELECT t.user_id INTO v_winner FROM (
        SELECT user_id, SUM(qty) OVER (ORDER BY user_id) AS upto FROM wafi_stakes WHERE event_id = p_event
    ) t WHERE t.upto > v_pick ORDER BY t.upto LIMIT 1;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = v_event.item_id;
    IF v_item.id IS NULL THEN
        PERFORM wafi_move(v_winner, v_event.pot, 'win', 'Tombola gagnée : ' || v_event.title);
    ELSIF EXISTS (SELECT 1 FROM shop_purchases p WHERE p.user_id = v_winner AND p.status = 'active'
                  AND (p.item_id = v_item.id OR p.role_id = v_item.role_id)) THEN
        -- Il a déjà le lot : sa valeur en pièces, sans jamais dépasser le pot.
        PERFORM wafi_move(v_winner, LEAST(v_item.price, v_event.pot), 'win', 'Tombola gagnée : ' || v_event.title);
    ELSE
        -- Un rôle gagné est attribué par la reprise des achats non servis (`repair_ungranted`).
        INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at, created_at)
        VALUES (v_winner, v_item.id, v_item.kind, v_item.name,
                -- Un rôle impossible à donner est « remboursé » : le gagnant touche sa valeur, bornée au pot.
                CASE WHEN v_item.kind = 'role' THEN LEAST(v_item.price, v_event.pot) ELSE 0 END, v_item.role_id,
                CASE WHEN v_item.duration_days IS NULL THEN NULL ELSE NOW() + make_interval(days => v_item.duration_days) END,
                NOW() - INTERVAL '3 minutes');
    END IF;
    UPDATE wafi_events e SET status = 'done', winner_id = v_winner WHERE e.id = p_event;
    RETURN 'done';
END $$;
