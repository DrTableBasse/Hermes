-- 030 : salons où un membre muté reçoit une surcharge de refus (un autre rôle y autorise l'écriture).
ALTER TABLE automod_cases ADD COLUMN IF NOT EXISTS locked_channel_ids BIGINT[] DEFAULT '{}';
