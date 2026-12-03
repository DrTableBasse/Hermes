-- 033 : types de tickets modifiables (panneau Discord + site).
-- Les tables ticket_panels / ticket_types viennent de la migration 005 (absentes de init.sql,
-- qui ne contient aucune table de tickets) : cette migration les complète.

ALTER TABLE ticket_types ADD COLUMN IF NOT EXISTS slug     TEXT;
ALTER TABLE ticket_types ADD COLUMN IF NOT EXISTS prefix   TEXT    NOT NULL DEFAULT 'ticket';
ALTER TABLE ticket_types ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ticket_types ADD COLUMN IF NOT EXISTS enabled  BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE ticket_types ADD COLUMN IF NOT EXISTS fields   JSONB   NOT NULL DEFAULT '[]'::jsonb;

-- Lignes de l'ancien assistant (migration 005) : sans formulaire, elles ne doivent pas apparaître dans la liste.
UPDATE ticket_types SET enabled = FALSE WHERE slug IS NULL;
UPDATE ticket_types SET slug = 'type-' || id WHERE slug IS NULL;
ALTER TABLE ticket_types ALTER COLUMN slug SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ticket_types_slug_idx ON ticket_types (slug);

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS answers JSONB;

-- Panneau du serveur (un seul serveur) : créé seulement si le serveur est connu (automod_config).
INSERT INTO ticket_panels (guild_id, category_id, title, description)
SELECT c.guild_id,
       COALESCE((SELECT NULLIF(value, '')::bigint FROM bot_settings WHERE key = 'ticket_category'),
                777139814599491584),
       'Support SaucisseLand',
       'Choisis le type de demande dans la liste : un formulaire s''ouvrira, puis un salon privé sera créé pour toi.'
FROM (SELECT guild_id FROM automod_config ORDER BY guild_id LIMIT 1) c
WHERE NOT EXISTS (SELECT 1 FROM ticket_panels p WHERE p.guild_id = c.guild_id);

-- Les cinq types de départ.
INSERT INTO ticket_types
    (panel_id, guild_id, slug, prefix, position, enabled, label, emoji, description, welcome_message, fields)
SELECT p.id, p.guild_id, v.slug, v.prefix, v.position, TRUE, v.label, v.emoji, v.description, '', v.fields
FROM (SELECT id, guild_id FROM ticket_panels ORDER BY id LIMIT 1) p
CROSS JOIN (VALUES
    ('support', 'support', 1, 'Support', '🛠️', 'Un problème, une question, de l''aide',
     '[{"label":"Sujet","required":true,"long":false,"placeholder":"Résume ta demande en une phrase"},{"label":"Description","required":true,"long":true,"placeholder":"Explique ta demande en détail"}]'::jsonb),
    ('partenariat', 'partenariat', 2, 'Partenariat', '🤝', 'Proposer un partenariat avec ton serveur ou ton projet',
     '[{"label":"Nom du serveur ou du projet","required":true,"long":false,"placeholder":null},{"label":"Lien (invitation ou site)","required":true,"long":false,"placeholder":"https://"},{"label":"Taille de la communauté","required":false,"long":false,"placeholder":"Nombre de membres ou d''abonnés"},{"label":"Ce que vous proposez","required":true,"long":true,"placeholder":"Décris le partenariat que tu imagines"}]'::jsonb),
    ('signalement', 'signalement', 3, 'Signalement', '🚨', 'Signaler un membre ou un comportement',
     '[{"label":"Membre concerné (pseudo ou ID)","required":true,"long":false,"placeholder":null},{"label":"Lien du message ou du salon","required":false,"long":false,"placeholder":"Clic droit sur le message, puis Copier le lien"},{"label":"Ce qui s’est passé","required":true,"long":true,"placeholder":"Explique les faits avec le plus de précisions possible"}]'::jsonb),
    ('candidature', 'candidature', 4, 'Candidature staff', '🎖️', 'Postuler pour rejoindre l''équipe',
     '[{"label":"Âge","required":true,"long":false,"placeholder":null},{"label":"Disponibilités par semaine","required":true,"long":false,"placeholder":"Par exemple : 5 heures, surtout le soir"},{"label":"Expérience de modération","required":true,"long":true,"placeholder":"Serveurs déjà modérés, outils connus"},{"label":"Pourquoi vous","required":true,"long":true,"placeholder":"Ce qui te motive et ce que tu apporterais"}]'::jsonb),
    ('autre', 'ticket', 5, 'Autre', '❓', 'Toute autre demande',
     '[{"label":"Sujet","required":true,"long":false,"placeholder":null},{"label":"Message","required":true,"long":true,"placeholder":null}]'::jsonb)
) AS v(slug, prefix, position, label, emoji, description, fields)
ON CONFLICT (slug) DO NOTHING;
