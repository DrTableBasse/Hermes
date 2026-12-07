-- Streamers : message d'annonce dédié et pause par fiche, réglés sur le site. Idempotente.
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS message    TEXT;                          -- NULL : message par défaut
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS enabled    BOOLEAN NOT NULL DEFAULT TRUE; -- FALSE : en pause, rien n'est annoncé
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS updated_by BIGINT;
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'live_sources_message_len') THEN
        ALTER TABLE live_sources ADD CONSTRAINT live_sources_message_len CHECK (char_length(message) <= 1000);
    END IF;
END $$;
