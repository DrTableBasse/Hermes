# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## Project Overview

**Hermes** is a modular Discord bot + web platform for the SaucisseLand community. The v2 codebase uses a 4-container Docker stack. There is also legacy root-level code (`main.py`, `cogs/`, `utils/`) from v1 — prefer the `bot/` subdirectory for any new work.

Bot-specific conventions (cog pattern, DB rules, startup order, logging) live in `bot/CLAUDE.md`.

## Tests

```bash
cd web && npm test && npm run lint     # vitest + ESLint (site)
cd bot && pytest                       # requirements-dev.txt
cd web-api && pytest                   # requirements-dev.txt
sh e2e/run.sh                          # parcours Playwright du site (Docker et Node sur le PC)
```

### Versions des bibliothèques

Tout est figé, pour que les tests et la production tournent avec les mêmes versions : `requirements.txt` et `constraints.txt` (dépendances indirectes) de `bot/` et `web-api/`, `package-lock.json` pour le site et `e2e/`. Ne jamais remettre de `>=`. Mettre à jour : changer les versions, reconstruire les images, régénérer `constraints.txt` (`pip list --format=freeze` dans un `python:3.15-slim` neuf), rejouer les quatre suites. discord.py n'est exercé que par `cd bot && pytest` : les tests de bout en bout remplacent le bot.

### Tests de bout en bout (`e2e/`)

Design : `docs/superpowers/specs/2026-12-08-tests-e2e-design.md`. Pile jetable `hermes-e2e` (db, web, web-api, faux bot) sur `http://localhost:3100`, détruite à la fin (`KEEP=1` la garde ; un nouveau lancement refuse tant qu'elle existe) ; ni le `.env` ni `compose.yml` ne sont lus. `sh e2e/run.sh <filtre>` ne lance qu'une partie et saute la couverture.

- **Une nouvelle route de web-api qui modifie quelque chose demande un cas de bout en bout, ou une exemption motivée dans `e2e/exemptions.json`** : sinon la suite entière échoue. Après l'ajout, régénérer `e2e/routes.json` (`cd web-api && python -m scripts.export_routes`, un test le vérifie).
- **Une route de l'API interne du bot** ajoutée ou changée : régénérer `e2e/fake-bot/contract.json` (`cd bot && python -m scripts.export_contract`). Le faux bot refuse tout appel hors contrat ou sans réponse déclarée (`e2e/fake-bot/reponses/`, ou `bot.answer` dans le test).
- **Une réponse du bot qui change** (champ, statut) : mettre à jour `e2e/fake-bot/reponses/` et les `bot.answer` des tests. Seules les requêtes sont comparées au contrat ; les réponses sont écrites à la main.
- Vérifier l'effet : base et `audit_events` quand web-api écrit ; requête reçue par le faux bot **et** message affiché, succès et refus, quand l'action est relayée. Données inventées seulement (dépôt public).
- Les noms accessibles se comparent par sous-chaîne (« Activer » est dans « Désactiver ») : `exact: true` au besoin. Les tests partagent une base : remettre ce qu'on change.

---

## Architecture — Docker Stack (see `compose.yml`)

### Service responsibilities

**`bot/`** — Discord bot process
- Connects to Discord, loads cogs, syncs slash commands
- Runs an **internal FastAPI** (`bot/api.py`, port 8001) on the Docker network only — `web-api` calls it to trigger Discord actions (kick, ban, timeout, warn, command toggle)
- Internal API is bearer-token protected via `BOT_API_TOKEN`

**`web-api/`** — REST API (internal Docker network only)
- Not exposed directly; Next.js proxies requests via `/api/proxy/[...path]`
- Auth: validates sessions via BetterAuth tables (reads from web's DB session)
- Rate limited via slowapi; CORS allows only `localhost:3000` and `web:3000`
- Calls `http://bot:8001` for Discord moderation actions
- Shares `/app/media` volume with the bot container

**`web/`** — Next.js 16 frontend (App Router, React 19, Tailwind 4, next-intl)
- All routes are under `src/app/[locale]/` — single locale `fr`, served without prefix (`localePrefix: 'as-needed'`)
- Old v1 URLs (`/fr/leaderboard`, `/profile`…) are permanently redirected: `src/lib/legacy-redirects.ts`
- Next 16: middleware lives in `src/proxy.ts`; read `node_modules/next/dist/docs/` before relying on older Next APIs
- Auth via BetterAuth (Discord OAuth2); session cookie used across all requests
- API calls go through Next.js proxy routes at `/api/proxy/[...path]` → `web-api`
- Built with `output: 'standalone'` — runs as a Node.js server, not static

---

## Auth Flow

1. User clicks login → Discord OAuth2 redirect (handled by BetterAuth in `web/`)
2. BetterAuth stores the session in PostgreSQL (web's DB)
3. Subsequent requests: browser sends session cookie to Next.js
4. Next.js proxy forwards cookie to `web-api`
5. `web-api/middleware/auth_middleware.py` validates the session by reading BetterAuth tables directly from the DB

---

## Environment Variables

Create a `.env` file at the repo root (used by Docker Compose and local runs). See `.env.example` for the full list.

---

## Database Migrations

PostgreSQL 19, volume externe `hermes-postgres19` (installation neuve : `docker volume create hermes-postgres19`). Base 15 existante : `docs/ops/postgres-19.md`, avant tout `docker compose up`. Une prochaine version majeure demandera la même démarche, et `backup/Dockerfile` suit toujours la version de la base.

Schema lives in `db/init.sql`. Migrations are in `db/migrations/` (`NNN_name.sql`, idempotent, also reflected in `db/init.sql`). Apply them with `db/migrate.sh` (from the repo root; on the server it runs `psql` inside the `db` container): it records applied versions and checksums in `schema_migrations` and plays only the pending ones, each in its own transaction. `db/migrate.sh --status` lists them, `--dry-run` shows what would run. A modified, already-applied file is reported, never replayed. 001/002 (v1) are ignored. **Existing database without history** (production): run `db/migrate.sh --baseline NNN` once (NNN = last migration already applied) — without it the script refuses to run, because replaying everything is destructive (005 does `DROP TABLE tickets`). CI replays everything on purpose with `MIGRATE_ALLOW_REPLAY=1` (`ci/db-schema.sh`, `ci/test-migrate.sh`).

---

## Key Design Constraints

- **Async only** — no blocking I/O anywhere in bot or web-api code
- **The internal API shares the bot's event loop** (uvicorn is served via `asyncio.gather` in `bot/main.py`): a blocking call in an API route freezes the bot too
- **Slash commands are guild-scoped** — synced to `GUILD_ID` only, not globally
- **Root-level v1 code** (`main.py`, `cogs/`, `utils/`) is legacy; don't extend it
- **web-api is Docker-internal** — never expose it directly; all public traffic goes through the Next.js proxy at `/api/proxy/[...path]`

## Charge : plusieurs workers, Redis, caches

Chantier du 2026-12-15 (hypothèse : 10 000 visiteurs simultanés).

- **web-api tourne en plusieurs processus** (`WEB_CONCURRENCY`, réglé par `WEB_API_WORKERS`, 4 par défaut). Tout état en mémoire est donc **propre à chaque worker**. Ce qui doit être unique passe par :
  - `leader.py` pour le travail de fond unique : surveillance du bot, cloche, purge RGPD. Un verrou consultatif PostgreSQL est tenu par un seul worker, et repris s'il meurt. Toute nouvelle boucle qui ne doit tourner qu'une fois s'ajoute à sa liste dans `main.py`. Restent par worker : le vidage du journal et la capture d'erreurs.
  - `shared_state.py` (Redis, service `redis`, rien de persistant) pour l'anti-doublon des alertes (un envoi par heure, un ping par jour, 10 par heure pour tout web-api) et l'état « bot en panne ».
  - Les limites de débit (`limiter.py`). slowapi n'a pas de stockage asynchrone : c'est l'**exception assumée** à « aucune E/S bloquante » (Redis local, délai 100 ms, repli en mémoire).
  - Les quotas de l'export RGPD (`me_export.py`).
  - La rotation de `web-api.log`, protégée par `log_rotation.py` (verrou de fichier entre workers).
  - Sans `REDIS_URL` (tests), tout se comporte comme un processus seul. Données personnelles dans Redis : des IP (compteurs, 1 min) et des identifiants Discord (`export:*`, 24 h au plus).
- **Caches (30 s)** :
  - **Session** : web-api (`auth_middleware._sessions`) et BetterAuth (`cookieCache`). Choix du propriétaire : une déconnexion ou un droit retiré prend effet au plus 30 s après. Un test qui change les droits d'une session vide `clear_session_cache()`.
  - **Classements** : `cached_route` dans web-api seulement.
  - **Appels au bot** : `bot_client.cached` fait un seul calcul par clé expirée, et son cache est borné.
  - `cached_route` ne va **jamais** sur une route dont la réponse dépend du visiteur. Côté Next, une lecture avec `token` n'est jamais mise en cache (`server.ts`).
  - **Pas de `revalidate` Next sur une adresse non bornée** (page, recherche, identifiant de membre). Une lecture en cache part sans l'IP du visiteur : ses ratés sont comptés sous l'IP du site, dans un seul compteur de débit, et tombent en 429 pour tout le monde. Le `revalidate` est réservé aux adresses fixes (`/live`, `/events`, `/tags`…).
- **Connexions PostgreSQL** : `max_connections` (`PG_MAX_CONNECTIONS`, 200) doit couvrir workers × `WEB_API_PG_POOL_MAX`, plus une connexion de verrou par worker, plus le bot (10), le site (`PG_POOL_MAX`, 20) et la sauvegarde.
- **Montée en charge réelle** : un CDN (Cloudflare, prévu) devant les pages en cache. Le code ne fait que réduire le travail par requête.

---

## Sauvegardes

Le service `backup` (`backup/`) sauvegarde chaque nuit à 03:30 (Europe/Paris) la base et les médias dans `./backups/` (`daily/`, `weekly/`, `monthly/`, rotation 7/4/6), teste la restauration dans un cluster jetable et alerte sur le webhook `ALERT_WEBHOOK_URL` en cas d'échec. Copie hors serveur facultative par rclone (`RCLONE_REMOTE`, config dans `backup/config/rclone.conf`, non versionnée). Restauration : `docs/ops/restauration.md`. Tests : `ci/test-backup.sh` (job CI `backup:test`).

### Alertes (embed, ping, logs)

Toutes les alertes (bot, web-api, sauvegarde) partent dans un seul salon, en **embed** (titre, couleur, champs Service / Détecté à / Version…). Les alertes graves pinguent `ALERT_PING_USER_ID` (seul ID autorisé dans `allowed_mentions`) ; les « rétabli » et la sauvegarde réussie ne pinguent pas. Un fichier `logs-<service>-AAAAMMJJ-HHMM.txt` (≈300 dernières lignes) est joint : **tout est nettoyé avant envoi** (`alert_format.redact` côté Python, `redact_stream` côté `backup/lib/alert.sh`) et, si le nettoyage échoue, l'embed part sans fichier (« Logs : omis »). `bot/utils/alert_format.py` et `web-api/alert_format.py` sont identiques (test d'identité). Les logs fichier (`bot.log`, `web-api.log`, `backup.log`) vivent dans le volume partagé `logs_data` (`LOG_DIR`). `GIT_SHA` (affiché dans le champ Version) est passé au build : `GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build`.

**Erreurs avec trace** (design `docs/superpowers/specs/2026-12-08-alertes-erreurs-design.md`) : tout `ERROR` journalisé par le bot ou web-api part dans le salon d'alertes (`error_reports.py`, copies identiques ; handler sur la racine **et** les loggers uvicorn, à reposer après `uvicorn.Config`). Journaliser en `ERROR` = alerter : un refus normal reste en `WARNING`. Signature = type d'exception + ligne du dépôt ; ping à la première occurrence, au plus un envoi par heure et un ping par jour par signature, 10 par heure et par service. web-api signale aussi le bot muet (délai, connexion ; pas un 4xx/5xx ; rien tant que « bot en panne »). Une trace peut contenir du texte de membre : **le salon d'alertes est réservé aux administrateurs**. La personne lit « Le bot s'est viandé… » : `bot/utils/crash_notice.py` (**tout nouveau `DynamicItem` porte `@guard`**, un test le vérifie ; dans un `except`, `tell(interaction, conseil)`) et `web/src/lib/crash-message.ts` (toute réponse 5xx).

Attention : `ci/compose-config.sh` fait `cp .env.example .env` et écrase le `.env` racine ; ne le lancer en local qu'avec un `.env` sauvegardé (ou utiliser `docker compose --env-file .env.example config -q`).

---

## Automod

`bot/cogs/moderation/automod.py` supprime les infractions (mots bloqués, spam en rafale, mentions de masse, invitations externes), les journalise dans `automod_logs` et prévient le membre par DM (« infraction N/5 »). Au 5ᵉ strike sur 7 jours glissants, `bot/utils/automod_actions.py` pose le rôle `mute` (id par défaut `777129457227923456`, réglable), coupe le micro serveur et ouvre un ticket avec le dossier ; le staff tranche par les boutons du ticket (`Lever le mute`, `Avertir`, `Exclure`), `/automod cas-lever` ou la page `/admin/automod`. Le mute ne s'expire jamais seul ; rappel dans le salon d'alertes toutes les 24 h. Anti-raid : alerte staff seulement.

Réglages : table `automod_config` (une ligne par serveur), modifiés par `/automod …` (bot) ou la page du site (`web-api` écrit en base puis appelle `POST /automod/reload` du bot). Droits : lecture `moderation.view`, lever/exclure `moderation.act`, réglages et correction du rôle `settings.manage`.

Piège Discord : les autorisations de rôle l'emportent sur les refus. Un salon où un autre rôle (ex. `Membre`) autorise l'écriture rend le rôle `mute` inopérant ; `/automod audit` (ou le bouton du site) liste ces salons et `corriger` pose les refus manquants. Le filet de `on_message` supprime de toute façon les messages d'un membre muté hors de son ticket. Migration `028_automod.sql` : à appliquer avec `db/migrate.sh`.

---

## Modération (suite de l'automod)

Design et décisions : `docs/superpowers/specs/2026-12-02-moderation-suite-design.md`. Migration `031_moderation_suite.sql` (tables `moderation_reports`, `member_checks`, `appeals`).

- **Rapport hebdo** (`cogs/moderation/mod_report.py`, `utils/moderation_report.py`) : lundi 09:00 Europe/Paris, couvre les 7 jours précédents, un seul envoi par semaine (`moderation_reports`), rattrapé dans la semaine si le bot était arrêté. Salon : réglage `mod_report_channel`, sinon le salon du journal automod. `/moderation rapport` le génère à la demande (staff, comme les boutons). Un échec d'envoi ou l'absence de salon est réessayé toutes les heures (trace complète une seule fois). Un rapport par serveur et par semaine (migration `032`).
- **Vérification des nouveaux** (`cogs/moderation/member_check.py`) : un compte plus jeune que `raid_account_age_days` est signalé dans le salon du journal automod avec les boutons Approuver / Exclure (staff). Aucune restriction automatique. Sans salon de journal réglé, rien n'est signalé.
- **Contestation** (`cogs/moderation/appeals.py`, `utils/appeal_actions.py`) : `/contester` (réservé aux membres ayant un avertissement, une infraction automod récente, un cas ouvert ou une sanction du staff) ouvre un ticket avec le dossier ; Accepter lève le mute automod ouvert et remet le compteur de strikes à zéro (`count_strikes` lit `appeals`) ; si la levée échoue, la contestation redevient ouverte, Refuser prévient le membre. Les avertissements manuels ne sont jamais effacés tant que le membre est là ; la purge RGPD les efface 3 ans après son départ (voir « Purge RGPD »).


---

## Panneau de tickets

Design et plan : `docs/superpowers/specs/2026-12-03-ticket-panel-design.md`. Migration `033_ticket_types.sql` (colonnes `slug`, `prefix`, `position`, `enabled`, `fields` sur `ticket_types`, `answers` sur `tickets`, 5 types de départ ; n'est pas dans `init.sql`, les tables tickets viennent des migrations 003-012).

- **Panneau Discord** (`cogs/system/ticket_panel.py`) : un message permanent (ligne `ticket_panels`) avec une liste déroulante (vue persistante, `custom_id` `ticket_panel_select`) ; chaque type ouvre un formulaire de 5 champs au plus (`ticket_types.fields`). `/ticket panneau [salon]` (admin) publie ou met à jour le message ; le salon est mémorisé.
- **Types** : édités sur `/admin/tickets` (droit `tickets.manage`) ; web-api écrit en base puis appelle `POST /tickets/panel/refresh` du bot (un échec n'annule pas l'écriture, le site le signale). 25 types actifs au plus (limite de Discord). Un type référencé par des tickets ne se supprime pas : on le désactive.
- **Site** : `/tickets` propose le même formulaire (`GET /tickets/types`, `POST /tickets/open` limité à 3/min, l'identité vient de la session) ; le bot crée le salon via `POST /tickets/open` (interne).
- **Règle** : un seul ticket de panneau ouvert par membre (`type_id IS NOT NULL`) ; les tickets automod et contestation ne comptent pas. Verrou par membre contre la double création.

### Discussion des tickets sur le site

Design : `docs/superpowers/specs/2026-12-03-ticket-chat-design.md`. Migration `034_ticket_activity.sql`. Page `/tickets/[id]` (propriétaire ou `tickets.manage`) : le salon Discord reste la source de vérité (pas de table de messages) ; le bot relit l'historique (`GET /tickets/channel/{id}/messages`) et poste un embed « pseudo · via le site » sans mention possible. Images : PNG/JPEG/GIF/WebP, 5 Mo, type vérifié sur les octets (web-api puis bot), transmises en base64 au bot. Le bot écoute les messages des salons de tickets ouverts (cache 30 s, invalidé à l'ouverture/fermeture) : il enregistre qui a parlé en dernier (`last_author_is_owner`, `last_staff_message_id`) et crée une notification `ticket_reply` pour le membre quand le staff écrit (une seule non lue par ticket) ; ouvrir la discussion la marque lue. Indicateurs des listes : « Nouvelle réponse », « En attente du staff », « À toi de répondre », « À traiter » (admin). Le staff n'est pas notifié quand un membre écrit depuis le site (seul l'indicateur de la liste admin le signale).
Fermeture : le bouton Discord et le site (`POST /tickets/{id}/close`, propriétaire ou `tickets.manage`) passent par la même fonction `utils/ticket_close.close` (transcription, statut, salon renommé puis supprimé à 48 h ; refus si une publicité attend ; salon supprimé à la main : fermeture sans transcription). Seule une fermeture par le staff depuis le site est journalisée dans les actions (`ticket_staff_close`).

---

## WafiPiece et boutique

Design : `docs/superpowers/specs/2026-12-03-monnaie-boutique-design.md`. Migration `035_wafipiece.sql` (`wallets`, `wafi_ledger`, `shop_items`, `shop_purchases`). **La WafiPiece ne s'achète jamais avec de l'argent réel et ne se convertit en rien de réel.** Seules les fonctions SQL `wafi_move` / `wafi_buy` / `wafi_give` modifient un solde, et seul le bot les appelle (`bot/utils/shop.py`) ; **une seule exception** : web-api appelle `wafi_forget` pour la purge RGPD, et pour rien d'autre ; web-api lit la base et relaie achats et mouvements du staff (`/shop/*`). Barème (migration 039, calculé en base) : quêtes du jour et de la semaine, une par difficulté (`quest_deploy`), 3/6/10 pièces payées par le déclencheur `quest_coins` hors plafonds ; bump 5 (2/jour) ; passif (`activity_grant`) vocal 1/h, messages 1 pour 30, 5/jour ; hors quêtes 60/jour et 300/semaine (`wafi_move`). XP : message (1/min) 10, vocal 10 par quart d'heure, 500/jour. Une quête (XP et pièces) n'est payée qu'une fois par membre et par (period, week_start, difficulty), même redéployée (migration 042, table `quest_payouts`) ; `/quests` et le site affichent alors « déjà récompensée ». Les montants de quête sont aussi dans `weekly_quests.py` et `web/src/lib/quest-reward.ts` (affichage). Articles : rôle (débit puis attribution, remboursé si Discord refuse ; rôles à pouvoirs ou gérés par une règle refusés), titre de profil, protège-série (un seul jour manqué, série vocale). Commandes `/portefeuille`, `/boutique`, `/acheter`, `/pieces` (admin) ; pages `/boutique` et `/admin/boutique` (`settings.manage`). Migrations 036-037 : rôle GroFlex = portefeuille infini (affiché « -1 », achats gratuits seulement, ne crée jamais de pièces) ; `/donner` (100/jour envoyées et reçues, compte 30 j et 7 j sur le serveur) ; article boost d'XP ×2 (n'augmente pas les pièces). Test SQL : `ci/test-wafi.sql` sur une base jetable.

Rôles loués : `shop.CHANNEL_ROLE_IDS` liste les rôles vendables bien qu'ils ouvrent un salon (⭐ Super-Membre ; jamais de pouvoirs). Rappel en MP 48 h avant la fin (migration 046). `/role-definitif @membre` (staff) retire l'échéance du Super-Membre loué quand le membre a donné par PayPal.

Tombolas et paris (`cogs/system/gambling.py`, `utils/events.py`, migration 040) : `/tombola creer|tirer|annuler`, `/pari creer|resultat|annuler` (staff) ; les membres participent par les boutons persistants de l'annonce. Seules `wafi_stake`, `wafi_settle`, `wafi_cancel` déplacent des pièces : solde réel (jamais l'infini), pari au prorata sans création de pièces, lot de tombola = pot ou article de la boutique (jamais un texte libre), le créateur d'un pari n'y mise pas et qui a misé ne tranche pas. Participation aussi depuis `/boutique` (`utils/site_events.py`) : le bot ne liste et n'accepte que les événements d'un salon que le membre voit (fils privés exclus). Tirage automatique à la clôture ; pari sans résultat après 7 jours remboursé. Migration 044 : qui a des billets n'annule pas la tombola ; l'article d'une tombola ouverte ne se supprime pas ; un boost gagné prolonge l'actif ; un rôle gagné déjà détenu est compensé en pièces (jamais retiré) ; une annonce non envoyée est retentée, sauf salon supprimé ou interdit (abandon avec un avertissement au journal) ; `grant_started` marque une attribution de rôle commencée.

Publicités (`cogs/system/ads.py`, `utils/ads.py`, migration 047) : `/publicite proposer` (500 pièces, une en attente et une publication tous les 14 jours), chaque demande ouvre un ticket `publicite-…` (membre et staff) avec les boutons « Publier » / « Refuser et rembourser » ; ce ticket ne se ferme pas tant que la demande n'est pas tranchée. Publication sans mention. Les pièces ne sont rendues que si le staff refuse : aucune expiration, et un envoi au staff raté est retenté. Seul le salon de publication se règle (`/publicite salon` ou `/admin/boutique` → `POST /ads/channels`, `utils/ads.configure`) ; fermées tant qu'il manque. `ad_config.review_channel_id` n'est plus utilisée. Aucune URL ni invitation dans le texte (lien à part, `https://`), mots bloqués de l'automod refusés avant débit ; état `publishing` pendant l'envoi, rendu au staff après 10 min s'il est resté bloqué ; avant d'envoyer ou de rembourser, le bot cherche la publication n° dans l'historique du salon (jamais deux fois, pas de remboursement d'une annonce en ligne). Un ticket ou un message de boutons disparu est recréé (toutes les 10 min). Seules `ad_submit` et `ad_reject` déplacent des pièces.

## Salon vocal personnel

Design : `docs/superpowers/specs/2026-12-04-salon-vocal-personnel-design.md`. Migration `041_voice_rooms.sql`. Article de boutique `voice_room` (prix à la semaine), échéance au plus à 28 jours, un salon par membre, plafond global `voice_room_config.max_active`. Seules `voice_rent`, `voice_renew` et `voice_refund` déplacent des pièces ; `wafi_buy` refuse le salon (`shop.buy` délègue à `utils/voice_rooms.rent`), et il ne peut pas être un lot de tombola.

Règle de droits : le locataire et ses invités ne reçoivent jamais que `view_channel` et `connect` (une permission de membre passe outre le rôle `mute`), retirés quand le membre est muté (au mute levé, le locataire d’un salon verrouillé les retrouve ; pas les invités). Aucune permission de gestion : tout passe par les boutons (`utils/voice_room_handlers.py`). Rappels à 48/24/2 h (MP + `user_notifications` `voice_room`). Messages écrits conservés (`voice_rental_messages`), lus sur `/admin/boutique` (`moderation.view`), effacés 90 jours après la fin. Catégorie réglée sur `/admin/boutique` : sans elle, rien ne se loue. Test SQL : `ci/test-voice-rooms.sql`.

## Statistiques : une seule forme partout

XP de la semaine et du mois : remises à zéro à 00:01 (Paris) et au démarrage, dès que la période stockée est passée (`XPManager.reset_periods`). Temps vocal : « 3 h 05 » (`formatVoice` côté site, `voice_time` côté bot, même forme dans web-api). Séries : toujours les deux, « Série en vocal » et « Série en messages », unité « j ». Une série rompue est remise à 0 en base (`StreakManager.expire_broken`, au démarrage et à 00:02, jour de Paris ; le protège-série laisse un jour à la série vocale) : les lecteurs lisent `current_streak` tel quel.

---

## Ancienneté

Chantier 4, livraison 1 (design `docs/superpowers/specs/2026-12-05-evenements-anniversaires-anciennete-design.md`). Migration `049_member_tenure.sql` : `member_tenure` (date d'arrivée, **jamais écrasée** tant que le membre est là : un membre qui revient avant la purge garde l'ancienne ; la purge RGPD l'efface 2 ans après son départ, et à son retour il repart de sa date Discord) et `tenure_milestones` (une seule félicitation par membre et par palier). `cogs/system/tenure.py` : enregistrement à l'arrivée, rattrapage au démarrage, à la reconnexion et à 00:05 (Paris) ; paliers 1, 2, 3, 5, 10 ans. Le premier passage est muet (marqueur `bot_settings.tenure_milestones_seeded`) ; ensuite message dans le salon des succès, sans ping. Rôles : condition de règle `seniority_years` (règles en `reconcile`, groupe exclusif `anciennete`). « Membre depuis le … » : `/stats` et profil public. Effacement RGPD : `DELETE FROM member_tenure` pour le `user_id` (un membre encore présent sera réenregistré avec sa date Discord). `tenure_milestones` est effacé avec l'ancienneté par la purge (2 ans après le départ) ; à la demande d'un membre présent, le garder (années seules) et le dire au demandeur : l'effacer le ferait féliciter à nouveau. Au déploiement des rôles, créer les 4 règles d'affilée, toutes en `reconcile`.

---

## Anniversaires

Chantier 4, livraison 2 (même design). Migration `050_birthdays.sql` : `birthdays` (jour et mois, jamais l'année) et `birthday_payouts` (une ligne par membre et par année : montant, échéance du rôle, annonce). Seules `birthday_set` (une modification tous les 30 jours, même après un retrait : `birthday_changes` garde la seule date du dernier changement) et `birthday_gift` (100 WafiPiece, hors plafonds, rien pour un portefeuille infini) écrivent date et cadeau ; web-api n'appelle que `birthday_set` et `DELETE`, seul le bot paie. Test SQL : `ci/test-birthdays.sql`.
`cogs/system/birthdays.py` + `utils/birthdays.py` : `/anniversaire definir|voir|retirer`, passage à 10:00 (Paris) puis toutes les 10 min (rattrapage le même jour, retrait des rôles échus) ; saisie du jour non fêtée ; 29/02 fêté le 28/02 hors bissextile. Réglages `birthday_channel` (vide : pas d'annonce) et `birthday_role` (créé s'il manque ; refusé s'il donne des pouvoirs). Seule mention : le membre fêté. Site : section « Anniversaire » de `/profil` (`/birthday/me`).
Effacement RGPD : `/anniversaire retirer` ou `DELETE FROM birthdays` ; `birthday_payouts` et `wafi_ledger` restent tant que le membre est là (écritures comptables) ; la purge RGPD les efface 2 ans après son départ (`wafi_forget`).

---

## Événements

Chantier 4, livraison 3 (design `docs/superpowers/specs/2026-12-05-evenements-anniversaires-anciennete-design.md`). Migration `051_community_events.sql` (`community_events`, `…_signups`, `…_reminders`, `…_presence`, `…_config`). `events` désigne les tombolas et paris : ici tout est préfixé `community_event`. Test SQL : `ci/test-community-events.sql`.

- La base porte l'état ; le bot seul agit sur Discord (`utils/community_events.py` : règles et base ; `community_events_flow.py` : cycle de vie ; `community_events_views.py` : annonce, boutons `cevent:` ; `cogs/system/community_events.py` : boucle d'une minute, écouteurs, `/evenement creer|modifier|annuler`). Boucle, boutons, API et écouteurs passent par `flow.lock`.
- Droit `events.manage` (site et Discord ; propriétaire et `admin_role` toujours) : staff, modifie et annule tout événement. **Tout membre** peut aussi créer (voir « Événements des membres »). Réglages (salon d'annonce, catégorie, durée maximale 15 à 240 min) sur `/admin/evenements`, droit `settings.manage` ; sans salon ou catégorie, rien ne se crée. Début futur, 30 jours au plus ; dates saisies en heure de Paris.
- Inscriptions : seule `community_event_signup` écrit (verrou de ligne ; « Peut-être » hors places) ; elles **ferment au début**. Le site passe par le bot pour que l'annonce suive.
- Rappels notés avant l'envoi (jamais deux fois, MP refusé non retenté), chacun dans sa fenêtre (24 h à 1 h avant, dernière heure, plage) : une fenêtre manquée est perdue. Au début : notification `community_event` (poussée par la cloche) et **seules mentions** (« Je viens », dans le fil).
- Salon vocal à T-30, `base_overwrites` seulement (aucune permission individuelle). Son nom finit par `· n°<id>` : le bot le reprend par ce nom après un arrêt, ne pas le renommer. Avertissement à 10 min avec « Prolonger de 30 min » (organisateur et staff). Salon supprimé à la main : événement clos avec compte rendu.
- Présences : comptées entre le début et la fin ; « venu » = 10 min cumulées. Une annonce supprimée à la main n'est pas republiée. Aucun message du salon n'est conservé.
- Les listes et pages se lisent sans connexion, mais les pseudos et le lien du vocal exigent une session.

### Salon d'annonces et transcription des fils

Migration `053_event_transcript.sql` (`transcript`, `transcript_at`). Le salon d'annonce est un salon texte dédié (bouton « Créer le salon d'annonces » sur `/admin/evenements`, `settings.manage` ; catégorie des animations `ANNOUNCE_CATEGORY_ID`) : tout le monde lit et **répond dans les fils** (`send_messages_in_threads`) mais n'écrit pas dans le salon et ne crée aucun fil ; les rôles `events.manage` et `admin_role` écrivent et créent des fils ; le bot gère les fils ; le rôle mute ne répond pas. Un salon vocal ou conférence ne peut pas porter de fil.
À la fin d'un événement (compte rendu publié **dans le salon**, plus dans le fil) ou à son annulation, le bot enregistre une transcription du fil (messages système exclus, pièces jointes par nom) puis **supprime le fil** ; une panne de lecture ou de suppression est retentée à chaque passage, la transcription n'est jamais perdue. Gardée 90 jours (`TRANSCRIPT_DAYS`, purge dans la boucle), lue par `events.manage` (`GET /community-events/{id}/transcript`, bouton « Transcription » de `/admin/evenements`). RGPD : contenu des membres, effacé avec le délai ; pas de copie ailleurs.

### Événements des membres

Migration `052_event_member_limits.sql` (colonnes de `community_event_config`). `/evenement creer` et « Proposer un événement » sur `/evenements` sont ouverts à tout membre présent sur le serveur ; le membre qui crée est l'organisateur (modifier, annuler, prolonger ; `/evenement modifier|annuler` et la page `/evenements/[id]` ne lui montrent que les siens). Seul le staff touche aux événements des autres. Un membre muté (rôle `mute`) ne crée pas. Durée : 4 h au plus, pour tous.

- **Limites des membres**, contrôlées dans le bot (`flow.create` et `flow.modify` quand le début change, sous `flow.lock`) selon le **jour de début en heure de Paris** ; les événements annulés ne comptent pas ; semaine = lundi 00:00 à lundi suivant (`ce.week_bounds`, juste aux changements d'heure). Réglages sur `/admin/evenements` (`settings.manage`) : `member_creation`, `member_weekly_max` (3), `member_day_max` (1, par membre), `day_max` (3, tous événements du jour, sur le serveur). `member_creation` faux ou un de ces nombres à 0 ferme la création aux membres. Refus : statut `quota` (HTTP 409) avec un message clair ; `forbidden` (403) pour non-membre, muté ou événement d'autrui. Déplacer un événement ne revérifie que la semaine ou le jour qui change.
- **Le staff** (`has_events_right` : `events.manage`, `admin_role`, propriétaire) **n'est soumis à aucune limite ni au filtre** (confirmé par le propriétaire). Ses événements comptent toutefois dans le total du jour que voient les membres.
- **Contenu des membres** : titre et description sans URL, adresse masquée ni invitation Discord (`ads.has_link`) et sans mot bloqué de l'automod (`ads.has_blocked_word`, même mécanisme que les publicités). Aucune mention ne passe (comme avant).
- **web-api** : `POST /community-events` pour tout membre connecté (identité = session, 5/min) ; `PATCH` et `POST …/cancel` pour le staff ou l'organisateur (`actor_id` transmis au bot, qui revérifie) ; `GET /community-events/options` (jeux, durée maximale, création ouverte) pour le formulaire des membres.


---

## Suggestions

Chantier 5. Migration `054_suggestions_polls_starboard.sql` (`suggestions`, `suggestion_votes` ; starboard et sondages, abandonnés, sont retirés par `055` et `057`). Cog `cogs/system/suggestions.py` ; logique dans `utils/suggestions.py`, `suggestions_views.py` (boutons persistants `sugg:`). Réglage (`/admin/reglages`) : `suggestion_channel` ; aucun salon n'est créé tout seul. Test : `bot/tests/test_suggestions.py`.

- **Suggestions** (idées de fonctionnalités pour le serveur Discord ou le site) : `/suggerer` (tout membre, 10 à 1000 caractères, 3 par 24 h, ni lien ni mot bloqué de l'automod, ni membre muté) publie un embed avec 👍/👎 **et ouvre un fil dessous** (migration `056`, colonne `thread_id`) : on discute dans le fil, jamais dans le salon ; un vote par membre (le même clic le retire, pas de vote pour la sienne). `/suggestion statut` (administration, ou droits réglés sur le site) : à l'étude, approuvée, refusée, réalisée + note ; chaque décision est annoncée dans le fil ; un statut final retire les boutons, **verrouille et archive le fil** et prévient l'auteur en MP. Droits du salon (`POST /suggestions/prepare-channel`, `suggestions.prepare_channel`) : tout le monde lit et répond dans les fils, personne n'écrit dans le salon ni ne crée de fil, seul le bot publie ; le rôle mute ne répond pas. Un fil refusé par Discord n'annule pas la suggestion.
- **RGPD** : les suggestions gardent l'identifiant de leur auteur ; pour effacer un membre, `DELETE FROM suggestions` / `suggestion_votes` pour son `user_id` (le message du salon reste à supprimer à la main).


---

## Alertes live

Chantier 7. Migration `058_live_alerts.sql` (`live_sources`, `live_announced`). Cog `cogs/system/live_alerts.py` (passages seulement), logique `utils/live_alerts.py`, clés `utils/live_keys.py`, tests `bot/tests/test_live_alerts.py` et `test_live_keys.py`.

**Aucune commande Discord.** Deux réglages, tous deux relayés par web-api (`routes/stream_alerts.py`) au bot, qui valide et écrit :
- **Streamers** (`/admin/streamers`, droit `streamers.manage`, design `docs/superpowers/specs/2026-12-07-streamers-design.md`, migration `059_streamers.sql`) : une fiche par chaîne et par salon, avec salon, rôle facultatif, **message dédié** (1000 caractères, variables `{streamer}` `{titre}` `{jeu}` `{lien}`, vide = message par défaut ; rendu par `render_message`, textes de la plateforme échappés, lien entre chevrons) et **pause**. Modification par corps complet (`PATCH /admin/stream-alerts/{id}` → `POST /live-alerts/{id}/update` du bot). Un non-administrateur ne choisit qu'un rôle sous son rôle le plus haut (contrôle web-api). Aperçu local sur la page ; « Envoyer un essai » part dans le salon d'essai du staff, sans mention (voir « Vérifier »).
- **Clés** (`/admin/reglages`) : **administrateurs** seulement (`is_admin` : propriétaire ou `admin_role` ; aucun droit du site ne suffit). Vérifiées auprès de la plateforme puis chiffrées dans `bot_settings` (clé dérivée de `SECRETS_KEY`, variable du `.env` donnée au bot seul ; à défaut de `BOT_API_TOKEN`, et les anciennes valeurs sont rechiffrées au démarrage). Changer `SECRETS_KEY` oblige à ressaisir les clés. Aucune clé de plateforme n'est lue dans le `.env`. L'identifiant client n'est renvoyé qu'aux administrateurs.

Annonce : mention du rôle + message dédié en contenu, embed (auteur = streamer, titre lié, jeu, spectateurs, aperçu ou miniature). Une plateforme injoignable à l'ajout renvoie « La plateforme ne répond pas », jamais « Chaîne introuvable ».

- **Twitch** : API officielle, jeton d'application (application gratuite sur dev.twitch.tv) ; sans clés, aucune alerte Twitch. Passage toutes les 2 min ; une alerte par diffusion (identifiant de diffusion), aperçu du direct, jeu et spectateurs.
- **YouTube** : flux RSS public de la chaîne, sans clé (saisie : adresse `youtube.com/channel/UC…` ou identifiant `UC…` ; un @pseudo n'est accepté qu'avec la clé YouTube, facultative, car YouTube ne sert pas la page des chaînes à un serveur). Passage toutes les 10 min ; **le premier passage note l'existant sans l'annoncer** ; seules les vidéos de moins de 24 h sont annoncées. Une vidéo et un live ne se distinguent pas (même message « vidéo ou live »).
- **Garanties** : chaque diffusion ou vidéo n'est annoncée qu'une fois par alerte (réservée avant l'envoi, rendue si Discord refuse, nouvel essai au passage suivant) ; seule la mention du rôle choisi est possible (jamais @everyone, jamais un rôle administrateur) ; un salon supprimé ne perd pas l'annonce ; réservations purgées après 90 jours.

---

## Vérifier (administration)

Design : `docs/superpowers/specs/2026-12-10-admin-tests-design.md`. Un bouton « Vérifier » contrôle un réglage sans rien envoyer ni écrire : `components/admin/check-button.tsx` → `GET /admin/checks/{cible}` (web-api, droit de la page où la cible se règle ; rôles et clés : administrateurs) → `GET /checks/{cible}` du bot (`utils/checks.py`). **Tout nouveau réglage de type salon, catégorie, rôle ou adresse déclare son contrôle** dans `checks.py` (un test le vérifie). Les adresses saisies ne sont contactées que si elles sont publiques (`utils/public_http.py`). Un contrôle raté est un résultat normal : jamais d'`ERROR`. Réglage `test_channel` « Salon d'essai (staff) » : créé privé par Hermes, signalé s'il est visible hors staff.

**Envoyer un essai** (`utils/test_send.py`, `POST /admin/tests/{cible}`, 5/min, journalisé) : le message réel avec des valeurs d'exemple, dans ce salon seulement et seulement s'il est réservé au staff. Toujours le même code de rendu que le vrai message, `AllowedMentions.none()`, préfixe « Essai », composants grisés sous `essai:…`, aucune écriture. Une annonce nouvelle ne s'ajoute aux cibles qu'avec l'accord du propriétaire.

Aussi : « Vérifier » et « Envoyer un essai » par fiche de jeu (`game:<clé>`, `games.manage` : rôle, forum, droit de ping, sujet « Recherche Joueurs » actif ou archivé ; l’essai est le ping de recherche de joueurs ; la création d’un jeu publie ce sujet s’il manque) ; « Vérifier » par fiche de streamer (`stream:<id>`, `streamers.manage`) ; « Essayer une phrase » sur `/admin/automod` (`moderation.view`, `POST /automod/test-phrase`, aperçu sans strike ni journal, hors spam) ; « Envoyer une alerte d'essai » sur Réglages (administrateurs, webhook depuis web-api, sans ping).

**Règle du propriétaire : toute fonctionnalité configurable se teste** (design `docs/superpowers/specs/2026-12-11-tout-testable-design.md`). Un nouveau réglage de salon s'ajoute à `test_send.SETTING_TESTS` ou à `NOTHING_TO_SEND` avec sa raison (un test le vérifie) ; cela remplace l'accord préalable demandé plus haut pour une nouvelle annonce.

**Simuler** (`utils/simulate.py`, `POST /admin/simulations/{purchase|quest|command|ticket|event|automod|ad|suggestion}`, depuis la page où la règle se règle) : la vraie règle tourne dans `db_manager.sandbox()`, une transaction **toujours annulée** par laquelle passe tout accès à la base de la tâche ; aucun appel qui modifie Discord, rien en parallèle dedans (une seule connexion). Toute nouvelle simulation a son cas dans `bot/tests/test_simulate_db.py`, qui compare la base avant et après (`sh ci/test-simulations.sh`, Docker requis ; sauté par `pytest` seul).

---

## Journal du site

Design : `docs/superpowers/specs/2026-12-07-journal-du-site-design.md`. Migration `060_site_journal.sql`. Deux couches, page `/admin/journal` :

- **Requêtes** (`site_requests`) : chaque requête reçue par web-api, sauf `/health`, est enregistrée par le middleware ASGI `journal_middleware.py` (le plus externe dans `main.py`), sans jamais faire attendre ni échouer la requête : file en mémoire (`journal.py`, 10 000 lignes au plus) vidée par lots toutes les 2 s. Méthode, adresse, gabarit de route, statut, durée, auteur (`user_id`, noté par `get_current_user`/`get_optional_user`), IP (`x-client-ip` du proxy Next), navigateur. Le **corps** n'est gardé que pour les routes classées `gestion` dans `journal_registry.py` : secrets masqués (`secret`, `password`, `token`, `key`), 4 Ko au plus, fichiers réduits à nom, type et taille. Purge à **90 jours**.
- **Actions** (`audit_events`, source `site`) : chaque route de gestion appelle `routes.admin._log` (ou `_log_failure` quand le bot refuse) ; une modification ne garde que les champs changés (`journal.changes` → `avant`/`après`) ; jamais de secret, ni de texte de ticket ou d'article saisi sur le site. Exception voulue par le propriétaire : le **texte d'un commentaire supprimé par le staff** est gardé (`comment_delete`, `details.texte`).
- **Discord** (`audit_events`, source `hermes`, onglet « Discord », `?origine=discord`) : « tout doit être log » (propriétaire, 2026-12-07). Commandes slash (`record_command`, options complètes jusqu'à 4000 caractères, `/confess` compris), commandes refusées faute de droits (`command_permissions.check_interaction`, `details.refus`), et via l'écouteur `on_interaction` de `main.py` chaque **bouton** (`custom_id`, libellé lu dans le message), **menu** (`choix`, noms résolus) et **formulaire** (`champs` par libellé, libellés contenant secret, password, token, key, mot de passe, mdp, jeton ou clé masqués ; réponses aux formulaires de tickets gardées en clair, choix du propriétaire), kind `interaction`, actions `bouton`/`menu`/`formulaire`. Enregistré à la réception : `success` d'un composant dit qu'il est arrivé, pas que l'action a réussi. Tous les membres, pas seulement le staff. Purge à 365 jours (`audit_journal`). Sur `/admin/audit`, `texte` (commentaire supprimé) et `champs` (formulaires) sont masqués sans `moderation.content`, comme le texte des messages. **Confessions** (`/confess`) : visibles des seuls administrateurs (`is_admin`, choix du propriétaire). Pour les autres elles n'existent ni sur `/admin/journal` ni sur `/admin/audit` (CSV compris, `CONFESSION_SQL`) : même anonymisée, une ligne datée permettrait un recoupement. `/confess` n'alimente ni compteur de commandes ni succès (migration `061`), et le salon de log des confessions doit rester réservé aux administrateurs. `request_id` relie une action à sa requête. Le staff qui agit sur le bien d'un membre (événement, réponse de ticket, suppression de commentaire) est journalisé ; le membre sur son propre bien ne l'est pas. Purge à 365 jours (par le bot).
- **Garde-fou** : `tests/test_journal_registry.py` exige que toute route POST/PUT/PATCH/DELETE soit classée (`gestion`, `membre`, `apercu`) ; `tests/test_journal_actions.py` exige un cas de test qui vérifie la ligne d'audit pour chaque route `gestion`. **Une nouvelle route de gestion doit donc être classée, journalisée et testée.**
- **Panne** : base injoignable ou lente → le lot revient en file (heure d'origine gardée, `ON CONFLICT DO NOTHING`) et rien n'est signalé avant 3 min ; lot refusé par la base (perdu), file pleine ou action non écrite → alerte immédiate. Alerte `journal` dans le salon d'alertes, au plus une par 15 min pour tous les workers (`shared_state.claim`).
- **Accès** : droit `journal.view` (« Voir le journal du site ») pour l'onglet Actions ; l'onglet Requêtes (IP, navigateur, corps) et le lien vers la requête sont réservés aux administrateurs (`is_admin`), refusés par web-api à tout autre. Toute consultation du journal est elle-même enregistrée.
- **RGPD** : finalité sécurité du site et contrôle des actions du staff (intérêt légitime), rien d'autre. Droit d'accès : export des lignes du membre (`site_requests` et `audit_events` filtrés sur son `user_id` / `actor_id` / `target_id`). Effacement : refusable tant que court la durée de conservation de sécurité (90 j / 365 j), à dire au demandeur. Les réponses aux formulaires Discord (tickets, publicités…) et le texte des commentaires supprimés sont dans `audit_events.details` : à inclure dans un export d'accès. Texte d'information pour les mentions légales : `docs/ops/journal-mentions-legales.md`.

---

## Export RGPD

Design : `docs/superpowers/specs/2026-12-08-export-rgpd-design.md`. Le membre télécharge ses données (ZIP) depuis `/profil` : `GET /me/export` (`web-api/routes/me_export.py`, identité de la session seule, 3 par 24 h et par membre, un à la fois, 60 s). Code dans `web-api/rgpd/` : `registry.py` (la liste de ce qui sort), `mask.py` (retire les autres personnes), `export.py` (archive en mémoire, rien d'écrit ni conservé). Sans accès au site : `python -m rgpd <identifiant>` (procédure dans `docs/ops/registre-traitements.md`).

**Toute nouvelle table ou colonne se classe dans `web-api/rgpd/registry.py`** (job `db:export`, `ci/test-export.sh`) ; au déploiement, lancer `docker compose exec -T web-api python -m rgpd --check` (la production peut avoir des tables héritées). Une colonne qui nomme quelqu'un d'autre ne s'exporte pas ; un nouveau menu Discord n'entre dans `mask.SAFE_MENUS` que s'il ne liste jamais de membres.

---

## Purge RGPD

Design : `docs/superpowers/specs/2026-12-08-purge-rgpd-design.md`. Migration `063_rgpd_purge.sql` (`left_at`, `purged_at` sur `user_voice_data`, fonction `wafi_forget`). Texte public : `docs/ops/mentions-legales.md` (« Combien de temps »). Les mentions légales décrivent la purge active : ne les republier sur `/mentions-legales` qu'après le passage en `RGPD_PURGE=actif`.

- **Date de départ** : le bot pose `left_at` quand un membre part, la remet à NULL à son retour, et donne une date aux anciens partis après une synchronisation complète seulement (`last_seen`). Sans `left_at`, rien n'est purgé.
- **Étape 1, 2 ans après le départ** : tout est effacé ou anonymisé sauf les sanctions. La ligne `user_voice_data` est réduite à `user_id`, `left_at`, `purged_at`, `is_member`. Commentaires, articles, suggestions et médias gardent leur texte et s'affichent « Ancien membre ». **Étape 2, 3 ans** : sanctions effacées, puis la ligne ; plus rien ne désigne le membre. Un membre banni sur Discord garde ses sanctions tant que le ban dure.
- **Sécurités** : `POST /members/present` du bot (refuse tant que le cache des membres n'est pas complet) dit qui est revenu ; si le bot ne répond pas ou si `bot_heartbeats` a plus de 5 minutes, rien n'est effacé ce jour-là. Une transaction par membre, qui reverrouille sa ligne et revérifie son départ. Un membre avec un état non final (ticket ouvert, ou fermé depuis moins de 7 jours dont le salon n'est pas supprimé ; publicité en attente, mise ouverte, location en cours, cas ou contestation ouverts, événement à venir) est sauté et repris au passage suivant.
- **Code** : `web-api/rgpd/purge_rules.py` (une règle par colonne : `delete`, `anonymize`, `staff`, `name`, `sanction`, `custom:…`), `purge.py` (candidats, vérification, rapport), `purge_handlers.py` (application d'un membre), `purge_loop.py` (passage quotidien à 04:30 Europe/Paris, après la sauvegarde de 03:30). **Nouvelle table ou colonne = une règle dans `purge_rules.py`**, sinon le job `db:export` échoue. **Nouvelle source de date d'un membre** (table sans `user_voice_data` qui porte une date) : l'ajouter à `_ORPHAN_SOURCES` dans `purge.py`, sans quoi un identifiant orphelin sans date n'est jamais purgé.
- **`RGPD_PURGE`** (`.env.example`) : `essai` (défaut) calcule tout et n'efface rien ; `actif` efface ; toute autre valeur, la boucle ne fait rien. Aperçu : `docker compose exec -T web-api python -m rgpd --purge-apercu`. Rapport d'un passage actif : `audit_events` (source `site`, kind `rgpd`, action `purge`), nombres seulement. Bot injoignable 3 jours de suite : alerte sans ping.
- **Mise en service** (faite le 2026-12-08, en `essai`) : `python -m rgpd --check` **avant** la 063 (image web-api construite, `docker compose run --rm --no-deps -T web-api python -m rgpd --check` : il doit ne signaler que les clés que la 063 corrige, et aucune ligne sans membre), puis la migration 063 avec `db/migrate.sh` **avant** de redémarrer le bot et web-api (un bot neuf sans 063 casse `sync_member`), puis `--check` à nouveau (code 0), puis l'aperçu, remis au propriétaire. Passer en `actif` **seulement avec son accord**, puis republier `/mentions-legales`. L'effacement est irréversible, hors six mois de sauvegardes.
- **Limites** (dites dans les mentions légales) : le texte d'un membre parti dans le ticket d'un autre reste tant que ce ticket existe ; le texte anonymisé garde un nom qu'il contiendrait ; un pseudo porté aussi par un autre membre n'est pas effacé des lignes où il figure en texte (homonymes épargnés, comptés dans le rapport) ; une mention par un ancien pseudo n'est pas retrouvée ; les transcriptions de tickets déjà envoyées dans le salon Discord de transcriptions (`TICKET_TRANSCRIPT_ID`) ne sont pas touchées (ce qui est sur Discord reste sur Discord) ; les sauvegardes gardent tout au plus six mois de plus ; du texte libre d'un membre peut subsister chez d'autres (aperçu d'une réponse de ticket dans la notification d'un autre, motif d'un mouvement de pièces) ; pour les départs antérieurs au déploiement la date est estimée (dernière fois vu) et la purge peut venir un peu avant les 2 ans réels. Les journaux (`audit_events` 365 j, `site_requests` 90 j) gardent leur durée propre.
