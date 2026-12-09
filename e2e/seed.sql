-- Données de départ des tests de bout en bout. Tout est inventé.
INSERT INTO "user" (id, name, "discordId", "isAdmin", "isRedacteur", "sitePermissions", "updatedAt") VALUES
  -- updatedAt dans le futur : les droits ne sont jamais recalculés auprès de Discord.
  ('e2e-membre',  'Merguez',   '900000000000000001', FALSE, FALSE, '{}',                      NOW() + INTERVAL '1 day'),
  ('e2e-autre',   'Chipolata', '900000000000000002', FALSE, FALSE, '{}',                      NOW() + INTERVAL '1 day'),
  ('e2e-delegue', 'Andouille', '900000000000000003', FALSE, FALSE, '{streamers.manage}',      NOW() + INTERVAL '1 day'),
  ('e2e-admin',   'Saucisson', '900000000000000004', TRUE,  TRUE,  '{}',                      NOW() + INTERVAL '1 day');

INSERT INTO session (id, token, "userId", "expiresAt") VALUES
  ('e2e-s-membre',  'e2eTokenMembre0000000000000000001', 'e2e-membre',  NOW() + INTERVAL '7 days'),
  ('e2e-s-autre',   'e2eTokenAutre00000000000000000002', 'e2e-autre',   NOW() + INTERVAL '7 days'),
  ('e2e-s-delegue', 'e2eTokenDelegue000000000000000003', 'e2e-delegue', NOW() + INTERVAL '7 days'),
  ('e2e-s-admin',   'e2eTokenAdmin00000000000000000004', 'e2e-admin',   NOW() + INTERVAL '7 days');

INSERT INTO user_voice_data (user_id, username) VALUES
  (900000000000000001, 'Merguez'),
  (900000000000000002, 'Chipolata'),
  (900000000000000003, 'Andouille'),
  (900000000000000004, 'Saucisson')
ON CONFLICT (user_id) DO UPDATE SET username = EXCLUDED.username;

-- Pouls du bot en avance : web-api ne doit pas croire le bot en panne pendant les tests.
INSERT INTO bot_heartbeats (minute)
SELECT generate_series(date_trunc('minute', NOW()), date_trunc('minute', NOW()) + INTERVAL '3 hours', INTERVAL '1 minute')
ON CONFLICT DO NOTHING;

-- Objets ouverts par les pages à identifiant.
INSERT INTO articles (id, author_id, title, slug, content, published)
VALUES (9001, 900000000000000004, 'Article d''essai', 'article-essai', 'Contenu **inventé** pour les tests.', TRUE);

INSERT INTO community_events (id, guild_id, title, description, starts_at, ends_at, organizer_id)
VALUES (9001, 900000000000000100, 'Soirée d''essai', 'Rien de réel.',
        NOW() + INTERVAL '2 days', NOW() + INTERVAL '2 days 1 hour', 900000000000000001);

INSERT INTO tickets (id, guild_id, channel_id, user_id, ticket_number, subject)
VALUES (9001, 900000000000000100, 900000000000000401, 900000000000000001, 1, 'Ticket d''essai');

-- Sans lien d'invitation, l'accueil affiche « Invitation indisponible ».
INSERT INTO bot_settings (key, value) VALUES ('invite_url', 'https://discord.gg/essai')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;

-- Un jeu (annonces « Qui joue ce soir ? ») et un type de ticket.
INSERT INTO site_games (key, name, color, position, active, emoji, discord_role_id, provisioned)
VALUES ('essai', 'Jeu d''essai', '#8b5cf6', 1, TRUE, '🎲', 900000000000000202, TRUE);

INSERT INTO ticket_panels (id, guild_id, channel_id, category_id)
VALUES (9001, 900000000000000100, 900000000000000301, 900000000000000300);
INSERT INTO ticket_types (id, panel_id, guild_id, label, welcome_message, slug, prefix, position, enabled, fields)
VALUES (9001, 9001, 900000000000000100, 'Question d''essai', 'Bonjour.', 'essai', 'essai', 0, TRUE,
        '[{"label": "Ta question", "required": true, "long": true, "placeholder": null}]');

INSERT INTO user_notifications (user_id, type, title) VALUES (900000000000000001, 'level_up', 'Niveau d''essai');

-- Sa session est détruite par le test de déconnexion : personne d'autre ne s'en sert.
INSERT INTO "user" (id, name, "discordId", "isAdmin", "isRedacteur", "sitePermissions", "updatedAt")
VALUES ('e2e-partant', 'Saucisse', '900000000000000005', FALSE, FALSE, '{}', NOW() + INTERVAL '1 day');
INSERT INTO session (id, token, "userId", "expiresAt")
VALUES ('e2e-s-partant', 'e2eTokenPartant000000000000000005', 'e2e-partant', NOW() + INTERVAL '7 days');
INSERT INTO user_voice_data (user_id, username) VALUES (900000000000000005, 'Saucisse')
ON CONFLICT (user_id) DO UPDATE SET username = EXCLUDED.username;

-- Boutique : un article, des pièces pour Merguez et son salon vocal en location.
INSERT INTO wallets (user_id, balance) VALUES (900000000000000001, 1000);
INSERT INTO shop_items (id, kind, name, price) VALUES (9001, 'title', 'Titre d''essai', 50);
INSERT INTO voice_rentals (user_id, status, expires_at) VALUES (900000000000000001, 'active', NOW() + INTERVAL '3 days');

-- Un clip dans la galerie, à masquer puis supprimer.
INSERT INTO gallery_items (id, message_id, author_id, kind, clip_url, clip_provider, caption)
VALUES (9001, 900000000000000601, 900000000000000001, 'clip', 'https://medal.tv/clips/essai', 'medal', 'Clip d''essai');

-- Modération : un avertissement à retirer, des cas, contestations et comptes en attente de décision.
INSERT INTO warn (user_id, reason, create_time, moderator_id)
VALUES (900000000000000002, 'Avertissement d''essai', EXTRACT(EPOCH FROM NOW())::BIGINT, 900000000000000004);
INSERT INTO automod_cases (id, guild_id, user_id)
VALUES (9001, 900000000000000100, 900000000000000002), (9002, 900000000000000100, 900000000000000003);
INSERT INTO appeals (id, guild_id, user_id, reason)
VALUES (9001, 900000000000000100, 900000000000000002, 'Motif d''essai'),
       (9002, 900000000000000100, 900000000000000003, 'Autre motif d''essai');
INSERT INTO member_checks (id, guild_id, user_id, reasons)
VALUES (9001, 900000000000000100, 900000000000000002, '{compte récent}'),
       (9002, 900000000000000100, 900000000000000003, '{compte récent}');
