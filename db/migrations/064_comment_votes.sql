-- Votes sur les commentaires d'articles. La route de vote visait des colonnes qui n'ont jamais existé.
-- Le nombre de votes se compte à la lecture. Idempotente.
CREATE TABLE IF NOT EXISTS comment_votes (
    comment_id INTEGER     NOT NULL REFERENCES article_comments(id) ON DELETE CASCADE,
    user_id    BIGINT      NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (comment_id, user_id)
);
