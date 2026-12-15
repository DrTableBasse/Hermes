-- Index des lectures fréquentes sous charge. Idempotente.
-- Classement XP (`/leaderboard/xp`, `/xp/leaderboard`) : tri sur total_xp, sans index jusqu'ici.
CREATE INDEX IF NOT EXISTS idx_user_xp_total ON user_xp(total_xp DESC);
-- Mises d'un membre (`/shop/events`, `utils/site_events.listing`) : la clé primaire commence par event_id.
CREATE INDEX IF NOT EXISTS idx_wafi_stakes_user ON wafi_stakes(user_id);
