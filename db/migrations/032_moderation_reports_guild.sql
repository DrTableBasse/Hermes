-- 032 : un rapport hebdomadaire par serveur et par semaine (la clé était la semaine seule).
ALTER TABLE moderation_reports ADD COLUMN IF NOT EXISTS guild_id BIGINT;
UPDATE moderation_reports
   SET guild_id = COALESCE((SELECT guild_id FROM automod_config ORDER BY guild_id LIMIT 1), 0)
 WHERE guild_id IS NULL;
ALTER TABLE moderation_reports ALTER COLUMN guild_id SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE i.indrelid = 'moderation_reports'::regclass AND i.indisprimary AND a.attname = 'guild_id'
    ) THEN
        ALTER TABLE moderation_reports DROP CONSTRAINT moderation_reports_pkey;
        ALTER TABLE moderation_reports ADD PRIMARY KEY (guild_id, week_start);
    END IF;
END
$$;
