# Administration, « Vérifier », livraison 1 (salon d'essai, réglages, rôles, clés)

**Spec :** `docs/superpowers/specs/2026-12-10-admin-tests-design.md`
**Exécution :** en ligne sur `feat/admin-essais`, relecture bot et web/web-api à la fin.

## Contraintes
- Vérifier n'envoie rien et n'écrit rien : jamais `settings.configured_channel` / `ensure_channel`.
- Un contrôle raté est un résultat normal : `WARNING` au plus. Aucun secret dans une réponse ou un journal.
- Plateforme muette : 424 « La plateforme ne répond pas », jamais « clé invalide ».
- Droit = celui qui permet de modifier ce qu'on teste (réglage de rôle : administrateur ; clés : administrateur ;
  panneau de tickets : `tickets.manage` ; le reste : `settings.manage`).

## À surveiller
1. Un salon dont Hermes ne voit même pas : un seul problème (« Voir le salon »), pas une liste.
2. `@everyone` réglé dans `staff_roles` ne rend pas le salon d'essai « réservé au staff ».
3. Une adresse interne (IP, nom, redirection) n'est jamais contactée.
4. Un réglage changé à l'instant est vérifié avec sa nouvelle valeur (lue en base).
5. Un champ modifié mais non enregistré ne se vérifie pas (bouton désactivé).

## Tâche 1 : salon d'essai
- `settings_registry.py` (bot et web-api, identiques) : `test_channel` « Salon d'essai (staff) », groupe Salons,
  `channel_name="essais-hermes"`.
- `bot/utils/test_channel.py` : `staff_roles(guild)`, `private_overwrites(guild)`, `visibility(guild, channel)`.
- `settings.ensure_channel` : `test_channel` est créé avec `private_overwrites`.
- Tests : créé privé ; visible par un rôle hors staff, par `@everyone` ; accès individuel signalé sans bloquer.

## Tâche 2 : contrôles du bot
- `bot/utils/checks.py` : `run(bot, guild, target) -> {"status": "ok"|"problems"|"unused"|"unreachable",
  "problems": [str], "notes": [str]} | None`. Cibles `setting:<clé>`, `keys:twitch`, `keys:youtube`,
  `events:announce`, `events:category`, `ads:channel`, `voice:category`, `automod:log`, `automod:mute`,
  `tickets:panel`.
- `bot/utils/public_http.py` : `content_type(url)` ; résolveur filtrant les adresses non publiques.
- `bot/api.py` : `GET /checks/{target}` (404 si inconnue).
- Tests `test_checks.py`, `test_public_http.py` : chaque réglage visible de type salon, catégorie, rôle, URL ou
  liste de rôles a un contrôle ; un cas par famille et par « À surveiller » 1 à 4.

## Tâche 3 : web-api
- `routes/checks.py` : `GET /admin/checks/{target}`, droits ci-dessus, 20/min, bot muet 502, `unreachable` 424.
- Tests `test_checks.py` : droits par cible, 404, 424, 502.

## Tâche 4 : site
- `components/admin/check-button.tsx` : `CheckButton({ target, name, disabled? })` : bouton « Vérifier »
  (nom accessible « Vérifier », description <name>), résultat sous lui.
- Boutons : lignes de Réglages (salons, catégories, rôles, listes de rôles, URL), clés Twitch et YouTube
  enregistrées, réglages des événements, publicités, salons vocaux, automod (journal, rôle mute), panneau (Tickets).
- Tests : succès, problèmes, sans effet, erreur ; désactivé quand le champ est modifié.

## Tâche 5 : e2e et docs
- `e2e/fake-bot/contract.json` régénéré, réponse par défaut pour `/checks/…`, un parcours.
- `CLAUDE.md` : section « Vérifier ».
