-- Anniversaires : jour et mois seulement, jamais l'année. Effacement RGPD : DELETE FROM birthdays
-- (/anniversaire retirer) ; birthday_payouts et wafi_ledger restent (écritures comptables).
CREATE TABLE IF NOT EXISTS birthdays (
    user_id    BIGINT PRIMARY KEY,
    day        SMALLINT NOT NULL,
    month      SMALLINT NOT NULL,
    set_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT birthdays_date_check CHECK (
        month BETWEEN 1 AND 12 AND day >= 1 AND day <=
        CASE WHEN month = 2 THEN 29 WHEN month IN (4, 6, 9, 11) THEN 30 ELSE 31 END)
);

-- Dernier changement de date (sans la date) : gardé après un retrait, sinon retirer puis
-- redéfinir contournerait la limite des 30 jours.
CREATE TABLE IF NOT EXISTS birthday_changes (
    user_id    BIGINT PRIMARY KEY,
    changed_at TIMESTAMPTZ NOT NULL
);

-- Une ligne par membre et par année civile : un seul cadeau. Porte aussi le rôle à retirer et l'annonce.
CREATE TABLE IF NOT EXISTS birthday_payouts (
    user_id      BIGINT NOT NULL,
    year         SMALLINT NOT NULL,
    amount       INTEGER NOT NULL,
    paid_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    role_id      BIGINT,
    role_until   TIMESTAMPTZ,
    role_removed BOOLEAN NOT NULL DEFAULT FALSE,
    announced    BOOLEAN NOT NULL DEFAULT FALSE,
    role_given   BOOLEAN NOT NULL DEFAULT FALSE,
    notified     BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (user_id, year)
);

-- Statut 'invalid', 'unchanged', 'too_soon' ou 'ok' ; une date modifiable tous les 30 jours.
CREATE OR REPLACE FUNCTION birthday_set(p_user BIGINT, p_day INT, p_month INT)
RETURNS TABLE (status TEXT, next_change TIMESTAMPTZ) LANGUAGE plpgsql AS $$
DECLARE
    v_row     birthdays%ROWTYPE;
    v_found   BOOLEAN;
    v_changed TIMESTAMPTZ;
BEGIN
    IF p_day IS NULL OR p_month IS NULL OR p_month NOT BETWEEN 1 AND 12 OR p_day < 1
       OR p_day > (CASE WHEN p_month = 2 THEN 29 WHEN p_month IN (4, 6, 9, 11) THEN 30 ELSE 31 END) THEN
        RETURN QUERY SELECT 'invalid'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;
    -- Le verrou de cette ligne sérialise les demandes d'un même membre.
    INSERT INTO birthday_changes (user_id, changed_at) VALUES (p_user, 'epoch')
    ON CONFLICT (user_id) DO NOTHING;
    SELECT c.changed_at INTO v_changed FROM birthday_changes c WHERE c.user_id = p_user FOR UPDATE;
    SELECT * INTO v_row FROM birthdays b WHERE b.user_id = p_user;
    v_found := FOUND;
    IF v_found AND v_row.day = p_day AND v_row.month = p_month THEN
        RETURN QUERY SELECT 'unchanged'::TEXT, v_changed + INTERVAL '30 days';
    ELSIF v_changed > now() - INTERVAL '30 days' THEN
        RETURN QUERY SELECT 'too_soon'::TEXT, v_changed + INTERVAL '30 days';
    ELSE
        INSERT INTO birthdays (user_id, day, month) VALUES (p_user, p_day, p_month)
        ON CONFLICT (user_id) DO UPDATE SET day = p_day, month = p_month, updated_at = now();
        UPDATE birthday_changes c SET changed_at = now() WHERE c.user_id = p_user;
        RETURN QUERY SELECT 'ok'::TEXT, now() + INTERVAL '30 days';
    END IF;
END $$;

-- Cadeau annuel, hors plafonds de wafi_move ; statut 'paid' ou 'already'. Portefeuille infini : 0 pièce.
CREATE OR REPLACE FUNCTION birthday_gift(p_user BIGINT, p_year INT, p_amount INT DEFAULT 100)
RETURNS TABLE (status TEXT, amount INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_infinite BOOLEAN;
    v_amount   INTEGER := p_amount;
BEGIN
    INSERT INTO birthday_payouts AS p (user_id, year, amount) VALUES (p_user, p_year, p_amount)
    ON CONFLICT (user_id, year) DO NOTHING;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'already'::TEXT, p.amount FROM birthday_payouts p
            WHERE p.user_id = p_user AND p.year = p_year;
        RETURN;
    END IF;
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.infinite INTO v_infinite FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF v_infinite THEN
        v_amount := 0;
        UPDATE birthday_payouts p SET amount = 0 WHERE p.user_id = p_user AND p.year = p_year;
    ELSE
        UPDATE wallets w SET balance = w.balance + v_amount WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, v_amount, 'birthday', 'Anniversaire ' || p_year);
    END IF;
    RETURN QUERY SELECT 'paid'::TEXT, v_amount;
END $$;
