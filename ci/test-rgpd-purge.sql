-- Purge RGPD : wafi_forget et clés étrangères vers user_voice_data, sur une base jetable ;
-- tout est annulé à la fin.
BEGIN;
-- Clés au nom inattendu (tables héritées) : la migration les retrouve par la colonne, pas par le nom.
ALTER TABLE warn DROP CONSTRAINT warn_user_id_fkey;
ALTER TABLE warn ADD CONSTRAINT legacy_warn_fk FOREIGN KEY (user_id) REFERENCES user_voice_data(user_id);
ALTER TABLE warn ADD CONSTRAINT legacy_warn_fk2 FOREIGN KEY (user_id) REFERENCES user_voice_data(user_id) ON DELETE SET NULL;
ALTER TABLE articles DROP CONSTRAINT articles_author_id_fkey;
ALTER TABLE articles ADD CONSTRAINT legacy_articles_fk FOREIGN KEY (author_id) REFERENCES user_voice_data(user_id);
\i db/migrations/063_rgpd_purge.sql
\i db/migrations/063_rgpd_purge.sql
DO $$
BEGIN
    ASSERT (SELECT count(*) FROM pg_constraint WHERE contype = 'f' AND conrelid = 'warn'::regclass
            AND confrelid = 'user_voice_data'::regclass) = 1, 'warn : une seule cle';
    ASSERT (SELECT confdeltype FROM pg_constraint WHERE contype = 'f' AND conrelid = 'warn'::regclass
            AND confrelid = 'user_voice_data'::regclass) = 'c', 'warn : CASCADE';
    ASSERT (SELECT count(*) FROM pg_constraint WHERE contype = 'f' AND conrelid = 'articles'::regclass
            AND confrelid = 'user_voice_data'::regclass) = 1, 'articles : une seule cle';
    ASSERT (SELECT confdeltype FROM pg_constraint WHERE contype = 'f' AND conrelid = 'articles'::regclass
            AND confrelid = 'user_voice_data'::regclass) = 'n', 'articles : SET NULL';
END $$;
DO $$
DECLARE
    v_open   INTEGER;
    v_canc   INTEGER;
    v_closed INTEGER;
    v_art    INTEGER;
    v_com    INTEGER;
    v_media  UUID;
    v_res    TEXT;
BEGIN
    -- Un membre avec portefeuille, registre, une mise close, une mise ouverte, un cadeau d'anniversaire.
    INSERT INTO user_voice_data (user_id, username, is_member) VALUES (9701, 'depart', FALSE), (9702, 'autre', TRUE);
    INSERT INTO wallets (user_id, balance) VALUES (9701, 50), (9702, 80);
    INSERT INTO wafi_ledger (user_id, delta, kind, reason, actor) VALUES
        (9701, 20, 'earn', 'a', NULL), (9701, 40, 'earn', 'b', NULL), (9701, -10, 'buy', 'c', NULL),
        (9702, 80, 'earn', 'autre', NULL);
    INSERT INTO birthday_payouts (user_id, year, amount) VALUES (9701, 2026, 100), (9702, 2026, 100);

    INSERT INTO wafi_events (kind, title, max_per_user, status, closes_at, created_by, channel_id)
    VALUES ('raffle', 'close', 5, 'done', now(), 1, 1) RETURNING id INTO v_closed;
    INSERT INTO wafi_events (kind, title, max_per_user, status, closes_at, created_by, channel_id)
    VALUES ('raffle', 'ouvert', 5, 'open', now() + INTERVAL '1 day', 1, 1) RETURNING id INTO v_open;
    INSERT INTO wafi_events (kind, title, max_per_user, status, closes_at, created_by, channel_id)
    VALUES ('raffle', 'annule', 5, 'cancelled', now(), 1, 1) RETURNING id INTO v_canc;
    INSERT INTO wafi_stakes (event_id, user_id, qty, paid) VALUES (v_canc, 9701, 1, 1);
    UPDATE wafi_events SET winner_id = 9701 WHERE id = v_closed;
    INSERT INTO wafi_stakes (event_id, user_id, qty, paid) VALUES
        (v_closed, 9701, 1, 1), (v_closed, 9702, 1, 1), (v_open, 9701, 2, 2);

    -- Une mise sur un événement ouvert bloque, sans rien changer.
    v_res := wafi_forget(9701);
    ASSERT v_res = 'open_stake', 'mise ouverte : ' || v_res;
    ASSERT (SELECT count(*) FROM wallets WHERE user_id = 9701) = 1, 'portefeuille intact';
    ASSERT (SELECT count(*) FROM wafi_ledger WHERE user_id = 9701) = 3, 'registre intact';
    ASSERT (SELECT count(*) FROM wafi_stakes WHERE user_id = 9701) = 3, 'mises intactes';
    ASSERT (SELECT count(*) FROM birthday_payouts WHERE user_id = 9701) = 1, 'cadeau intact';
    ASSERT (SELECT winner_id FROM wafi_events WHERE id = v_closed) = 9701, 'gagnant intact';

    -- Une publicité non tranchée bloque aussi.
    UPDATE wafi_events SET status = 'cancelled' WHERE id = v_open;
    INSERT INTO ad_requests (user_id, body, price, status) VALUES (9701, 'pub', 500, 'pending');
    v_res := wafi_forget(9701);
    ASSERT v_res = 'pending_ad', 'publicite : ' || v_res;
    ASSERT (SELECT count(*) FROM wallets WHERE user_id = 9701) = 1, 'portefeuille intact (pub)';
    UPDATE ad_requests SET status = 'publishing' WHERE user_id = 9701;
    ASSERT wafi_forget(9701) = 'pending_ad', 'en cours de publication';
    UPDATE ad_requests SET status = 'rejected' WHERE user_id = 9701;

    -- Tout est final : effacement, et rien de l'autre membre ne bouge.
    v_res := wafi_forget(9701);
    ASSERT v_res = 'ok', 'effacement : ' || v_res;
    ASSERT NOT EXISTS (SELECT 1 FROM wallets WHERE user_id = 9701), 'wallets';
    ASSERT NOT EXISTS (SELECT 1 FROM wafi_ledger WHERE user_id = 9701), 'wafi_ledger';
    ASSERT NOT EXISTS (SELECT 1 FROM wafi_stakes WHERE user_id = 9701), 'wafi_stakes (dont evenement annule)';
    ASSERT NOT EXISTS (SELECT 1 FROM birthday_payouts WHERE user_id = 9701), 'birthday_payouts';
    ASSERT (SELECT winner_id FROM wafi_events WHERE id = v_closed) IS NULL, 'winner_id';
    ASSERT (SELECT balance FROM wallets WHERE user_id = 9702) = 80, 'autre : solde';
    ASSERT (SELECT count(*) FROM wafi_ledger WHERE user_id = 9702) = 1, 'autre : registre';
    ASSERT (SELECT count(*) FROM wafi_stakes WHERE user_id = 9702) = 1, 'autre : mise';
    ASSERT (SELECT count(*) FROM birthday_payouts WHERE user_id = 9702) = 1, 'autre : cadeau';
    ASSERT wafi_forget(9701) = 'ok', 'rejouable';
    ASSERT wafi_forget(9799) = 'ok', 'membre inconnu';

    -- Suppression de la ligne du membre : données propres parties, contenu lu par d'autres gardé.
    INSERT INTO warn (user_id, reason, create_time, moderator_id) VALUES (9701, 'x', 1, 9702);
    INSERT INTO user_message_stats (user_id, channel_id) VALUES (9701, 1);
    INSERT INTO articles (author_id, title, slug, content) VALUES (9701, 't', 'rgpd-purge-test', 'c') RETURNING id INTO v_art;
    INSERT INTO article_comments (article_id, user_id, content) VALUES (v_art, 9701, 'salut') RETURNING id INTO v_com;
    INSERT INTO media (uploaded_by, filename, original_name, url) VALUES (9701, 'f', 'f', '/f') RETURNING id INTO v_media;
    DELETE FROM user_voice_data WHERE user_id = 9701;
    ASSERT NOT EXISTS (SELECT 1 FROM warn WHERE user_id = 9701), 'warn parti';
    ASSERT NOT EXISTS (SELECT 1 FROM user_message_stats WHERE user_id = 9701), 'user_message_stats parti';
    ASSERT (SELECT author_id IS NULL FROM articles WHERE id = v_art), 'article reste, auteur NULL';
    ASSERT (SELECT user_id IS NULL FROM article_comments WHERE id = v_com), 'commentaire reste, auteur NULL';
    ASSERT (SELECT uploaded_by IS NULL FROM media WHERE id = v_media), 'media reste, auteur NULL';

    -- Colonnes de départ, et colonnes à anonymiser nullables.
    ASSERT (SELECT left_at IS NULL AND purged_at IS NULL FROM user_voice_data WHERE user_id = 9702), 'dates vides';
    INSERT INTO gallery_items (message_id, author_id, approved_by, kind) VALUES (1, 9702, 9702, 'image');
    UPDATE gallery_items SET approved_by = NULL WHERE message_id = 1;
    INSERT INTO warn (user_id, reason, create_time, moderator_id) VALUES (9702, 'x', 1, 1);
    UPDATE warn SET moderator_id = NULL WHERE user_id = 9702;
END $$;
ROLLBACK;
SELECT 'purge RGPD OK';
