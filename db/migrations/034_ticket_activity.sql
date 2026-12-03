-- 034 : suivi de la discussion des tickets (indicateurs « en attente » et « nouvelle réponse »).
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS last_activity_at       TIMESTAMPTZ;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS last_author_is_owner   BOOLEAN;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS last_staff_message_id  BIGINT;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS owner_read_message_id  BIGINT;
