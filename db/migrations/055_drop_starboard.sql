-- Le starboard est abandonné : table et réglages retirés. Idempotente.
DROP TABLE IF EXISTS starboard_posts;
DELETE FROM bot_settings WHERE key IN ('starboard_channel', 'starboard_threshold');
