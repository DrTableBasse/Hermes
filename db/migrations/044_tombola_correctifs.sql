-- Correctifs des tombolas et paris. Aucune pièce n'est créée.

-- Lot gagné (et non acheté) : le bot ne suit jamais un rôle que le gagnant avait déjà, il en verse la valeur.
ALTER TABLE shop_purchases ADD COLUMN IF NOT EXISTS prize BOOLEAN NOT NULL DEFAULT FALSE;
-- Posé juste avant de donner le rôle : à la reprise, un rôle détenu vient alors de cet achat.
ALTER TABLE shop_purchases ADD COLUMN IF NOT EXISTS grant_started BOOLEAN NOT NULL DEFAULT FALSE;

-- Supprimer l'article d'une tombola ouverte changerait le lot en pot : refusé.
CREATE OR REPLACE FUNCTION shop_item_in_open_raffle() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM wafi_events e WHERE e.item_id = OLD.id AND e.kind = 'raffle' AND e.status = 'open') THEN
        RAISE EXCEPTION 'Cet article est le lot d''une tombola ouverte' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN OLD;
END $$;
DROP TRIGGER IF EXISTS shop_items_open_raffle ON shop_items;
CREATE TRIGGER shop_items_open_raffle BEFORE DELETE ON shop_items
    FOR EACH ROW EXECUTE FUNCTION shop_item_in_open_raffle();

-- Annulation : qui participe ne l'annule pas, tombola comme pari (l'annulation automatique n'a pas d'acteur).
CREATE OR REPLACE FUNCTION wafi_cancel(p_event INTEGER, p_actor BIGINT DEFAULT NULL) RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE v_event wafi_events%ROWTYPE;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' THEN RETURN 'closed'; END IF;
    IF EXISTS (SELECT 1 FROM wafi_stakes s WHERE s.event_id = p_event AND s.user_id = p_actor) THEN
        RETURN 'staked';
    END IF;
    PERFORM wafi_refund_event(p_event, v_event.title);
    UPDATE wafi_events e SET status = 'cancelled' WHERE e.id = p_event;
    RETURN 'cancelled';
END $$;

-- Comme en 040, avec : boost d'XP prolongé, lot marqué `prize`.
CREATE OR REPLACE FUNCTION wafi_settle(p_event INTEGER, p_actor BIGINT DEFAULT NULL, p_choice INTEGER DEFAULT NULL)
RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE
    v_event   wafi_events%ROWTYPE;
    v_item    shop_items%ROWTYPE;
    v_total   BIGINT;
    v_pick    BIGINT;
    v_winner  BIGINT;
    v_boost   INTEGER;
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
    IF v_item.kind = 'xp_boost' THEN
        SELECT p.id INTO v_boost FROM shop_purchases p
        WHERE p.user_id = v_winner AND p.kind = 'xp_boost' AND p.status = 'active'
        ORDER BY p.expires_at DESC LIMIT 1 FOR UPDATE;
    END IF;
    IF v_item.id IS NULL THEN
        PERFORM wafi_move(v_winner, v_event.pot, 'win', 'Tombola gagnée : ' || v_event.title);
    ELSIF v_boost IS NOT NULL THEN
        -- Un boost court déjà : le lot s'ajoute à sa suite (ou repart de maintenant s'il vient d'échoir).
        UPDATE shop_purchases p SET expires_at = GREATEST(p.expires_at, NOW()) + make_interval(days => v_item.duration_days)
        WHERE p.id = v_boost;
    ELSIF EXISTS (SELECT 1 FROM shop_purchases p WHERE p.user_id = v_winner AND p.status = 'active'
                  AND (p.item_id = v_item.id OR p.role_id = v_item.role_id)) THEN
        -- Il a déjà le lot : sa valeur en pièces, sans jamais dépasser le pot.
        PERFORM wafi_move(v_winner, LEAST(v_item.price, v_event.pot), 'win', 'Tombola gagnée : ' || v_event.title);
    ELSE
        -- Un rôle gagné est attribué par la reprise des achats non servis (`repair_ungranted`).
        INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at, created_at, prize)
        VALUES (v_winner, v_item.id, v_item.kind, v_item.name,
                -- Un rôle impossible à donner est « remboursé » : le gagnant touche sa valeur, bornée au pot.
                CASE WHEN v_item.kind = 'role' THEN LEAST(v_item.price, v_event.pot) ELSE 0 END, v_item.role_id,
                CASE WHEN v_item.duration_days IS NULL THEN NULL ELSE NOW() + make_interval(days => v_item.duration_days) END,
                NOW() - INTERVAL '3 minutes', TRUE);
    END IF;
    UPDATE wafi_events e SET status = 'done', winner_id = v_winner WHERE e.id = p_event;
    RETURN 'done';
END $$;
