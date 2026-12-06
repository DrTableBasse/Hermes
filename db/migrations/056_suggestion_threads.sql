-- Suggestions : un fil de discussion par suggestion (style forum). Idempotente.
ALTER TABLE suggestions ADD COLUMN IF NOT EXISTS thread_id BIGINT;
