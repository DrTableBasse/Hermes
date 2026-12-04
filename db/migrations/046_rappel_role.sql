-- Rappel avant la fin d'un rôle loué : échéance déjà signalée.
ALTER TABLE shop_purchases ADD COLUMN IF NOT EXISTS reminded_for TIMESTAMPTZ;
