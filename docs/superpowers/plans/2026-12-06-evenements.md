# Événements (chantier 4, livraison 3) Implementation Plan

**Goal:** le staff crée des événements ; les inscrits sont prévenus, un salon vocal temporaire s'ouvre, un compte rendu de présence est publié.

**Architecture:** la base porte l'état (événements, inscriptions, rappels, présences) ; le bot seul agit sur Discord et rattrape tout après un redémarrage à partir de la base ; web-api lit la base et relaie les actions au bot (`bot_client.bot_post`).

**Spec:** `docs/superpowers/specs/2026-12-05-evenements-anniversaires-anciennete-design.md`, sections « Livraison 3 », « Précisions après relecture », « Contraintes communes ». **Les lire en entier : chaque puce est une exigence.**

## Noms imposés (`events` est déjà pris par les tombolas et paris)
- Migration `db/migrations/051_community_events.sql`, reflétée dans `db/init.sql` ; test `ci/test-community-events.sql` ajouté à `ci/db-schema.sh`.
- Tables `community_events`, `community_event_signups`, `community_event_reminders` (PK event, user, kind : une seule fois par inscrit), `community_event_presence` (entrée, sortie) ; `community_event_config` (ou réglages du registre) : salon d'annonce, catégorie « Événements », durée maximale.
- Bot : `utils/community_events.py` (+ modules voisins si gros), `cogs/system/community_events.py`, commandes `/evenement creer|modifier|annuler`, `custom_id` préfixés `cevent:`.
- web-api : `routes/community_events.py`, préfixe `/community-events`. API interne du bot : `/community-events/...`.
- Site : `/evenements`, `/evenements/[id]`, `/admin/evenements` ; entrée de navigation ; droit `events.manage` (« Gérer les événements ») dans `web-api/permissions.py` ET `web/src/lib/permissions.ts` (mêmes clés, même ordre, testé) et partout où le bot connaît le catalogue.

## Global Constraints
- Staff seulement : droit `events.manage` sur le site ; sur Discord, le même contrôle (réutiliser la façon dont le bot lit `site_permissions` pour `/moderation` ou `tickets.manage` ; les administrateurs passent toujours).
- Durée ≤ plafond réglable (défaut et maximum 4 h), minimum 15 min ; début futur et au plus 30 jours à l'avance ; saisie et affichage en heure de Paris, stockage TIMESTAMPTZ.
- Sans catégorie réglée ou sans salon d'annonce : aucune création, message clair.
- Seules mentions : au début, les inscrits « Je viens », dans le fil de l'annonce (`allowed_mentions` limité à eux, par lots sous 2000 caractères). Tout autre message : `AllowedMentions.none()` ; titre et description saisis ne peuvent rien mentionner.
- Salon vocal : créé à T-30 min avec `utils.voice_room_perms.base_overwrites(guild, category, mute_role)` ; AUCUNE permission individuelle de membre ; supprimé après avertissement « Fermeture dans 10 min » ; bouton « Prolonger de 30 min » réservé à l'organisateur (et au staff), jamais au-delà du plafond.
- « Venu » = au moins 10 min cumulées ; sourds et muets comptent ; bots exclus. Aucun message écrit n'est conservé.
- Rappels : « Je viens » → MP 24 h avant, MP 1 h avant, notification `user_notifications` (type `community_event`, `related_id` = événement ; la poussée navigateur part de la cloche existante) au début avec le lien du vocal ; « Peut-être » → seulement 1 h avant. MP refusé : pas de réessai. Inscription après l'heure d'un rappel : non envoyé.
- La poussée « au début » ne doit pas dépendre du réglage « cloche » s'il existe un meilleur canal : utiliser l'existant (`push_preferences.bell`), ne rien inventer.
- Capacité : `SELECT … FOR UPDATE` sur l'événement dans une fonction SQL `community_event_signup(event, user, answer)` utilisée par le bot ET le site (le site passe par le bot pour que l'annonce soit mise à jour). « Peut-être » ne compte pas. Pas de liste d'attente.
- Async partout ; toute commande a `@command_enabled()` ; nouvelles commandes ajoutées à `web/src/content/commands.ts` ; notification `community_event` liée à `/evenements/{related_id}` dans `notification-bell.tsx`.

## Review Focus
- Redémarrage à chaque étape : avant T-30, salon ouvert, pendant l'événement, après la fin pendant que le bot est arrêté → un seul salon, aucun rappel en double, salon supprimé, présences refermées au plus tard à la fin de plage.
- Création de salon réussie puis écriture en base ratée (ou l'inverse) : pas de salon orphelin ni de second salon.
- Deux clics simultanés sur la dernière place ; clic après le début ou sur un événement annulé ; annonce supprimée à la main.
- Salon supprimé à la main avant la fin → clos avec compte rendu.
- Report d'horaire : rappels envoyés non rejoués, MP « horaire modifié », salon déjà ouvert supprimé si le nouveau début est à plus de 30 min.

## Tasks (TDD, un commit chacune)
1. **Migration 051 + test SQL** (Postgres jetable `postgres:15-alpine`, `ci/db-schema.sh` complet) : capacité, « Peut-être » hors places, retrait, refus sur événement annulé/terminé, rejeu de la migration.
2. **Bot, logique pure et accès base** : heures, validation, calcul des rappels dus, présences cumulées et pic, texte du compte rendu.
3. **Bot, cycle de vie** : annonce (vue persistante « Je viens » / « Peut-être » / « Je ne viens plus », réenregistrée au démarrage comme `cogs/system/gambling.py`), fil, boucle d'une minute sous verrou (rappels, ouverture, début, avertissement, fermeture, compte rendu), `on_voice_state_update`, salon supprimé, annulation, modification, commandes.
4. **API interne du bot et web-api** : liste à venir et passés, détail (inscrits, ma réponse, compte rendu), s'inscrire, créer, modifier, annuler, réglages ; limites de débit ; identité = session ; un membre non connecté ne s'inscrit pas.
5. **Site** : trois pages (formulaire de création avec jeu facultatif parmi `site_games`), 320 px, accessibilité, vitest + ESLint + build.
6. **CLAUDE.md** : section « ## Événements ».
