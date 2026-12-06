-- Événements : transcription du fil de l'annonce (gardée 90 jours) avant sa suppression.
ALTER TABLE community_events ADD COLUMN IF NOT EXISTS transcript JSONB;
ALTER TABLE community_events ADD COLUMN IF NOT EXISTS transcript_at TIMESTAMPTZ;
