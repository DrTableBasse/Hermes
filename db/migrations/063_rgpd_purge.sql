-- Purge RGPD (design 2026-12-08-purge-rgpd). Idempotente.

-- Date de départ du serveur (NULL : présent ou inconnu) et fin de l'étape 1 de la purge.
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS left_at   TIMESTAMPTZ;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS purged_at TIMESTAMPTZ;

-- Clés étrangères vers user_voice_data : à l'étape 2, la suppression de la ligne ne doit ni échouer
-- ni emporter un contenu lu par d'autres. Données propres au membre : elles partent avec lui (CASCADE) ;
-- contenu lu par d'autres (article, commentaire, média) : il reste, sans auteur (SET NULL).
-- Le nom des contraintes n'est pas supposé (tables héritées de la v1) : on les cherche dans pg_constraint,
-- on supprime toutes celles de la colonne, puis on crée la bonne. Rien n'est touché si elle est déjà en place.
DO $$
DECLARE
    t RECORD;
    c RECORD;
    v_ok BOOLEAN;
BEGIN
    FOR t IN SELECT * FROM (VALUES
        ('warn', 'user_id', 'c'), ('user_message_stats', 'user_id', 'c'),
        ('articles', 'author_id', 'n'), ('media', 'uploaded_by', 'n'), ('article_comments', 'user_id', 'n')
    ) AS v(tbl, col, act) LOOP
        SELECT count(*) = 1 AND bool_and(k.confdeltype = t.act) INTO v_ok
          FROM pg_constraint k
         WHERE k.contype = 'f' AND k.conrelid = t.tbl::regclass AND k.confrelid = 'user_voice_data'::regclass
           AND k.conkey = ARRAY[(SELECT a.attnum FROM pg_attribute a WHERE a.attrelid = t.tbl::regclass AND a.attname = t.col)];
        IF NOT COALESCE(v_ok, FALSE) THEN
            FOR c IN SELECT k.conname FROM pg_constraint k
                      WHERE k.contype = 'f' AND k.conrelid = t.tbl::regclass AND k.confrelid = 'user_voice_data'::regclass
                        AND k.conkey = ARRAY[(SELECT a.attnum FROM pg_attribute a WHERE a.attrelid = t.tbl::regclass AND a.attname = t.col)] LOOP
                EXECUTE format('ALTER TABLE %I DROP CONSTRAINT %I', t.tbl, c.conname);
            END LOOP;
            EXECUTE format('ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES user_voice_data(user_id) ON DELETE %s',
                           t.tbl, t.tbl || '_' || t.col || '_fkey', t.col,
                           CASE t.act WHEN 'c' THEN 'CASCADE' ELSE 'SET NULL' END);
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
