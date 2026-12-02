-- 029 : catégories que l'audit et la correction du rôle de mute ne touchent jamais.
ALTER TABLE automod_config ADD COLUMN IF NOT EXISTS audit_excluded_category_ids BIGINT[] DEFAULT '{}';
