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
