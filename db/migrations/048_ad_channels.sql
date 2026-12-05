-- Salons des publicités réglables séparément depuis le site : l'un des deux vide = publicités fermées.
ALTER TABLE ad_config ALTER COLUMN channel_id DROP NOT NULL;
ALTER TABLE ad_config ALTER COLUMN review_channel_id DROP NOT NULL;
