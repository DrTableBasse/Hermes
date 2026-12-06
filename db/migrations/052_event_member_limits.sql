-- Événements créés par les membres. member_creation = FALSE, day_max = 0 ou member_weekly_max = 0 ferment la
-- création aux membres ; member_day_max : événements d'un même membre le même jour (début, heure de Paris).
ALTER TABLE community_event_config
    ADD COLUMN IF NOT EXISTS member_creation   BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS member_weekly_max INTEGER NOT NULL DEFAULT 3 CHECK (member_weekly_max >= 0),
    ADD COLUMN IF NOT EXISTS member_day_max    INTEGER NOT NULL DEFAULT 1 CHECK (member_day_max >= 0),
    ADD COLUMN IF NOT EXISTS day_max           INTEGER NOT NULL DEFAULT 3 CHECK (day_max >= 0);
