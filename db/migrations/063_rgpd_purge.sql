-- Purge RGPD (design 2026-12-08-purge-rgpd). Idempotente.

-- Date de départ du serveur (NULL : présent ou inconnu) et fin de l'étape 1 de la purge.
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS left_at   TIMESTAMPTZ;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS purged_at TIMESTAMPTZ;

-- Clés étrangères vers user_voice_data : à l'étape 2, la suppression de la ligne ne doit ni échouer
-- ni emporter un contenu lu par d'autres.
-- Données propres au membre : elles partent avec lui (CASCADE).
DO $$
DECLARE t RECORD;
BEGIN
    FOR t IN SELECT * FROM (VALUES ('warn', 'user_id'), ('user_message_stats', 'user_id')) AS v(tbl, col) LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
             WHERE contype = 'f' AND conrelid = t.tbl::regclass AND confrelid = 'user_voice_data'::regclass
               AND confdeltype = 'c') THEN
            EXECUTE format('ALTER TABLE %I DROP CONSTRAINT IF EXISTS %I', t.tbl, t.tbl || '_' || t.col || '_fkey');
            EXECUTE format('ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES user_voice_data(user_id) ON DELETE CASCADE',
                           t.tbl, t.tbl || '_' || t.col || '_fkey', t.col);
        END IF;
    END LOOP;

    -- Contenu lu par d'autres (article, commentaire, média) : il reste, sans auteur (SET NULL).
    FOR t IN SELECT * FROM (VALUES ('articles', 'author_id'), ('media', 'uploaded_by'),
                                   ('article_comments', 'user_id')) AS v(tbl, col) LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
             WHERE contype = 'f' AND conrelid = t.tbl::regclass AND confrelid = 'user_voice_data'::regclass
               AND confdeltype = 'n') THEN
            EXECUTE format('ALTER TABLE %I DROP CONSTRAINT IF EXISTS %I', t.tbl, t.tbl || '_' || t.col || '_fkey');
            EXECUTE format('ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES user_voice_data(user_id) ON DELETE SET NULL',
                           t.tbl, t.tbl || '_' || t.col || '_fkey', t.col);
        END IF;
    END LOOP;
END $$;

-- Colonnes à anonymiser (mises à NULL à l'étape 1) : elles deviennent nullables.
ALTER TABLE articles          ALTER COLUMN author_id    DROP NOT NULL;
ALTER TABLE article_comments  ALTER COLUMN user_id      DROP NOT NULL;
ALTER TABLE gallery_items     ALTER COLUMN approved_by  DROP NOT NULL;
ALTER TABLE warn              ALTER COLUMN moderator_id DROP NOT NULL;
ALTER TABLE community_events  ALTER COLUMN organizer_id DROP NOT NULL;
ALTER TABLE wafi_events       ALTER COLUMN created_by   DROP NOT NULL;
ALTER TABLE voice_rental_bans ALTER COLUMN banned_by    DROP NOT NULL;
ALTER TABLE suggestions       ALTER COLUMN user_id      DROP NOT NULL;

-- Oubli des pièces d'un membre parti, appelé par la seule purge (web-api). Statuts :
-- 'ok', 'open_stake' (mise sur une tombola ou un pari ouvert), 'pending_ad' (publicité non tranchée).
-- Rien n'est modifié tant que le statut n'est pas 'ok'. Le portefeuille est verrouillé d'abord : un achat ou
-- une mise en cours se termine avant la vérification (même ordre que wafi_stake : l'événement n'est lu, pas verrouillé).
CREATE OR REPLACE FUNCTION wafi_forget(p_user BIGINT) RETURNS TEXT LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
    PERFORM 1 FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF EXISTS (SELECT 1 FROM wafi_stakes s JOIN wafi_events e ON e.id = s.event_id
                WHERE s.user_id = p_user AND e.status = 'open') THEN
        RETURN 'open_stake';
    END IF;
    IF EXISTS (SELECT 1 FROM ad_requests a WHERE a.user_id = p_user AND a.status IN ('pending', 'publishing')) THEN
        RETURN 'pending_ad';
    END IF;
    DELETE FROM wafi_stakes s WHERE s.user_id = p_user;
    DELETE FROM wafi_ledger l WHERE l.user_id = p_user;
    DELETE FROM birthday_payouts b WHERE b.user_id = p_user;
    UPDATE wafi_events e SET winner_id = NULL WHERE e.winner_id = p_user;
    DELETE FROM wallets w WHERE w.user_id = p_user;
    RETURN 'ok';
END $$;
