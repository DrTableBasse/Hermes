-- Salons des publicités réglables séparément depuis le site : l'un des deux vide = publicités fermées.
ALTER TABLE ad_config ALTER COLUMN channel_id DROP NOT NULL;
ALTER TABLE ad_config ALTER COLUMN review_channel_id DROP NOT NULL;
-- Message de validation du staff : perdu ou jamais envoyé, le bot le renvoie.
ALTER TABLE ad_requests ADD COLUMN IF NOT EXISTS review_channel_id BIGINT;
ALTER TABLE ad_requests ADD COLUMN IF NOT EXISTS review_message_id BIGINT;
