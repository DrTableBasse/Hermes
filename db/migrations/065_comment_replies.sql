-- Supprimer un commentaire ne doit plus emporter les réponses des autres membres : elles remontent au premier
-- niveau. La contrainte d'origine peut porter un autre nom selon l'âge de la base. Idempotente.
DO $$
DECLARE
    nom TEXT;
BEGIN
    FOR nom IN
        SELECT c.conname
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
        WHERE c.contype = 'f' AND c.conrelid = 'article_comments'::regclass AND a.attname = 'parent_comment_id'
    LOOP
        EXECUTE format('ALTER TABLE article_comments DROP CONSTRAINT %I', nom);
    END LOOP;
END $$;

ALTER TABLE article_comments ADD CONSTRAINT article_comments_parent_comment_id_fkey
    FOREIGN KEY (parent_comment_id) REFERENCES article_comments(id) ON DELETE SET NULL;
