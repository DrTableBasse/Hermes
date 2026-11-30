# Migrations, alertes, Qui joue ce soir, push : plan d'implémentation

> **Pour l'exécutant :** exécution en ligne (superpowers:executing-plans), tâche par tâche. Cases à cocher pour le suivi.

**Objectif :** livrer l'exécuteur de migrations, les alertes de santé, le tableau « Qui joue ce soir ? » et les notifications push décrits dans la spécification.

**Architecture :** `bot/` (API interne, tâches de fond) et `web-api/` (routes FastAPI, tâches de fond au démarrage) se surveillent mutuellement ; le site Next.js (`web/`) consomme les routes de `web-api` via le proxy. Les états se tiennent en PostgreSQL, les migrations passent par le nouveau `db/migrate.sh`.

**Pile :** Python 3.11 (discord.py, FastAPI, asyncpg, slowapi, pytest), `pywebpush`, Next.js 16, React 19, Tailwind 4, vitest, POSIX sh.

**Spécification :** `docs/superpowers/specs/2026-11-30-lfg-alertes-migrations-design.md`

## Contraintes globales

- Async partout, aucun appel bloquant dans `bot/` ni `web-api/` (CLAUDE.md).
- Migrations numérotées `NNN_nom.sql`, idempotentes, aussi reportées dans `db/init.sql` (CI : `ci/db-schema.sh`). Prochains numéros : 026 (annonces), 027 (push).
- Registres de réglages `bot/utils/settings_registry.py` et `web-api/settings_registry.py` identiques (un test le vérifie).
- Textes en français, vouvoiement des erreurs affichées aux membres, aucune mention Discord dans les alertes (`allowed_mentions` vide).
- Seuils : panne 3 minutes ; erreurs 5xx 10 et ERROR 20 sur 5 minutes ; ré-alerte au plus toutes les 30 minutes ; annonce : 140 caractères, 1 à 9 places, départ de −15 min à +24 h, visible 2 h après le départ, 1 annonce active par membre et par jeu ; écritures `10/minute`.
- Push : jamais sans abonnement explicite ; services de push autorisés : `fcm.googleapis.com`, `updates.push.services.mozilla.com`, `*.push.apple.com`, `*.notify.windows.com`.
- Aucun secret affiché ni commité (VAPID, webhook) ; le hook `.githooks/pre-commit` doit passer.

## Points de vigilance

- Annonce lancée par un membre qui perd son rôle de jeu entre-temps : l'annonce reste, aucune nouvelle ne passe.
- Bot injoignable pendant `POST /lfg` : refus clair (503), pas d'annonce créée sans vérification du rôle.
- Deux « Je viens » simultanés sur la dernière place : un seul passe (contrainte en base ou verrou), l'autre reçoit « complet ».
- Fichier SQL de migration avec un échec au milieu : rien n'est enregistré, la base reste comme avant.
- Abonnement push expiré (404/410) : supprimé sans faire échouer la livraison des autres.

---

### Tâche 1 : exécuteur de migrations

**Fichiers :** créer `db/migrate.sh`, `ci/test-migrate.sh` ; modifier `ci/db-schema.sh`, `CLAUDE.md` (section « Database Migrations »).

**Interfaces :** `db/migrate.sh [--status|--dry-run]` ; variable `PSQL` (commande psql, défaut `docker compose exec -T db psql -U hermes -d hermes`) ; sortie 0 si tout est appliqué ou rien à faire.

- [ ] Écrire `ci/test-migrate.sh` : lance `migrate.sh` deux fois sur la base jetable de la CI ; la 2e doit afficher « Aucune migration en attente » ; un `--status` liste chaque fichier `appliquée`.
- [ ] Implémenter `db/migrate.sh` : crée `schema_migrations(version, checksum, applied_at)`, joue chaque fichier non enregistré avec `psql -v ON_ERROR_STOP=1 -1`, enregistre version et SHA-256 ; somme différente : avertissement sans rejeu ; `--dry-run` liste sans rien jouer.
- [ ] Brancher `ci/test-migrate.sh` dans `ci/db-schema.sh` ; documenter dans `CLAUDE.md`.
- [ ] Vérifier sur une base PostgreSQL jetable locale (conteneur `postgres:15`), puis commit.

### Tâche 2 : logique d'alerte partagée

**Fichiers :** créer `web-api/alerting.py`, `bot/utils/alerting.py` (identiques), `bot/tests/test_alerting.py`, `web-api/tests/test_alerting.py`.

**Interfaces (produit) :**
```python
class Transition(Enum): NONE, DOWN, STILL_DOWN, RECOVERED
class DownTracker:
    def __init__(self, threshold: int = 3, renotify_s: float = 1800)
    def record(self, ok: bool, now: float) -> Transition
class RateWindow:
    def __init__(self, limit: int, window_s: float = 300, renotify_s: float = 1800)
    def hit(self, now: float) -> bool   # vrai = envoyer une alerte
```

- [ ] Tests : 2 échecs puis 1 succès → `NONE`,`NONE`,`NONE` ; 3 échecs → 3e renvoie `DOWN` ; échec continu avant 30 min → `NONE`, après → `STILL_DOWN` ; succès après panne → `RECOVERED` une fois ; `RateWindow(10)` : la 10e occurrence dans 5 min renvoie vrai, la 11e faux, vrai de nouveau après 30 min.
- [ ] Implémenter les deux classes (sans E/S) dans les deux fichiers ; test d'identité des deux fichiers dans `bot/tests/test_alerting.py`. Commit.

### Tâche 3 : alertes côté bot

**Fichiers :** modifier `bot/utils/settings_registry.py`, `web-api/settings_registry.py` (réglage `alert_channel`, type `channel`, `channel_name="alertes"`, `channel_type="text"`) ; créer `bot/cogs/system/health_watch.py` ; modifier `bot/utils/logging.py` ou `bot/main.py` pour le compteur d'ERROR ; tests `bot/tests/test_health_watch.py`.

**Interfaces :** `async def check_web_api(client) -> bool` (GET `http://web-api:8000/health`, vrai si 200) ; `def format_alert(kind: str, now: datetime) -> str` (heure de Paris) ; `class ErrorCounterHandler(logging.Handler)` incrémente un `RateWindow(20)` sur chaque `ERROR`.

- [ ] Tests : `format_alert("web_api_down", …)` contient « web-api ne répond plus » et l'heure ; `check_web_api` faux sur exception réseau et sur 500 ; le message part dans `alert_channel`, repli `admin_log_channel`, avec `allowed_mentions=discord.AllowedMentions.none()`.
- [ ] Implémenter le cog (tâche `tasks.loop(seconds=60)` après `wait_until_ready`) et le handler ; enregistrer le handler au démarrage. Commit.

### Tâche 4 : alertes côté web-api

**Fichiers :** créer `web-api/health_watch.py`, `web-api/discord_webhook.py` ; modifier `web-api/main.py` (tâche de fond au démarrage + middleware de comptage des 5xx), `compose.yml` (variable `ALERT_WEBHOOK_URL` pour `web-api`, `.env.example`) ; tests `web-api/tests/test_health_watch.py`.

**Interfaces :** `async def send_webhook(content: str) -> bool` (aucune mention, `False` sans `ALERT_WEBHOOK_URL`, jamais d'exception) ; `async def bot_alive(now: datetime) -> bool` (dernière ligne de `bot_heartbeats` ≤ 3 min **et** `bot_get("/health")` répond) ; `async def watch_loop()`.

- [ ] Tests : `send_webhook` sans URL renvoie faux et n'appelle pas le réseau ; avec URL, le corps JSON contient `allowed_mentions: {"parse": []}` ; trois vérifications ratées → un message « le bot ne répond plus », puis « rétabli » au succès ; 10 réponses 500 dans la fenêtre → une alerte d'erreurs.
- [ ] Implémenter, brancher dans `lifespan`/événement de démarrage, ajouter la variable dans compose. Commit.

### Tâche 5 : migration 026 et routes internes du bot

**Fichiers :** créer `db/migrations/026_lfg.sql` ; modifier `db/init.sql`, `bot/api.py` ; test `bot/tests/test_api_games_presence.py`.

**Interfaces (produit) :** tables `lfg_posts`, `lfg_joins` (spec) ; `GET /discord/members/{user_id}/games -> {"games": ["dbd", …]}` ; `GET /discord/games/presence -> {"games": [{"key": str, "members": int, "online": int}]}`.

- [ ] Tests : un membre avec le rôle du jeu `dbd` renvoie `["dbd"]` ; un jeu sans rôle configuré n'apparaît pas ; `presence` compte `online` = statut différent de hors ligne et exclut les bots.
- [ ] Écrire la migration (idempotente) et la copier dans `init.sql` ; implémenter les deux routes à partir de `GameManager.games`. Commit.

### Tâche 6 : routes web-api « Qui joue ce soir »

**Fichiers :** créer `web-api/routes/lfg.py`, `web-api/tests/test_lfg.py` ; modifier `web-api/main.py` (inclure le routeur).

**Interfaces (produit) :** `GET /lfg -> {"posts": [Post], "presence": [{"key","online"}] | null}` (public) ; `POST /lfg {game_key, starts_at, slots, note?} -> Post` ; `DELETE /lfg/{id}` ; `POST /lfg/{id}/join` ; `DELETE /lfg/{id}/join` ; `Post = {id, game_key, user_id, username, avatar, starts_at, slots, slots_left, note, joiners: [{user_id, username}]}`.

- [ ] Tests (une assertion par règle de la spécification) : non connecté → 401 ; sans le rôle du jeu → 403 ; départ à −20 min → 422 ; départ à +25 h → 422 ; `slots` 0 ou 10 → 422 ; note de 141 caractères → 422 ; seconde annonce active pour le même jeu → 409 ; bot injoignable → 503 ; auteur peut annuler, tiers non (403), détenteur de `games.manage` oui ; « Je viens » sur sa propre annonce → 409, annonce pleine → 409, deux demandes simultanées pour la dernière place → un seul succès ; `GET /lfg` n'inclut ni annonces annulées ni annonces dont `starts_at + 2 h` est passé ; compteur masqué (`null`) si le bot est injoignable.
- [ ] Implémenter (requêtes paramétrées, verrou `SELECT … FOR UPDATE` pour « Je viens », `@limiter.limit("10/minute")` sur les écritures, cache 60 s du compteur). Commit.

### Tâche 7 : page `/jouer`

**Fichiers :** créer `web/src/app/[locale]/jouer/page.tsx`, `web/src/components/lfg/lfg-board.tsx`, `web/src/components/lfg/lfg-form.tsx`, tests `web/src/components/lfg/__tests__/lfg-board.test.tsx` ; modifier `web/src/lib/api/types.ts`, `web/src/lib/api/client.ts`, `web/src/lib/api/server.ts`, `web/src/components/home/games-strip.tsx` (lien « Qui joue ce soir ? »), `web/src/app/sitemap.ts`.

**Interfaces :** types `LfgPost`, `LfgBoard` ; `api.lfg.create/cancel/join/leave` ; `getLfgBoard(): Promise<LfgBoard | null>`.

- [ ] Tests : filtre par jeu n'affiche que ses annonces ; carte affiche « 2 places restantes » et les noms de ceux qui viennent ; bandeau « 12 joueurs en ligne » absent quand `presence` est `null` ; visiteur non connecté : boutons remplacés par l'invitation à se connecter ; le formulaire refuse 141 caractères côté client.
- [ ] Implémenter la page (serveur) et les composants (client), respecter le style actuel (panneaux, puces, accent violet). Lint, types, tests, commit.

### Tâche 8 : migration 027 et API des préférences push

**Fichiers :** créer `db/migrations/027_push.sql`, `web-api/routes/push.py`, `web-api/push_policy.py`, tests `web-api/tests/test_push.py` ; modifier `db/init.sql`, `web-api/main.py`, `web-api/requirements.txt` (`pywebpush`).

**Interfaces (produit) :** `def endpoint_allowed(url: str) -> bool` (liste de la spécification, HTTPS uniquement) ; `GET /push/config -> {"enabled": bool, "public_key": str|null}` ; `GET /push/preferences` ; `PUT /push/preferences {lfg, lfg_games, bell, alerts}` (`alerts` refusé aux non-admins) ; `POST /push/subscriptions {endpoint, keys:{p256dh,auth}}` ; `DELETE /push/subscriptions {endpoint}`.

- [ ] Tests : `endpoint_allowed` accepte FCM, Mozilla, `web.push.apple.com`, `x.notify.windows.com`, refuse `http://fcm.googleapis.com`, `https://localhost`, `https://192.168.1.5/x`, `https://fcm.googleapis.com.evil.example/x` ; `alerts=true` par un non-admin → 403 ; sans clés VAPID, `enabled` faux ; inscrire deux fois le même endpoint ne duplique pas ; un membre ne lit ni ne supprime les abonnements d'un autre.
- [ ] Écrire la migration (idempotente, aussi dans `init.sql`) et les routes. Commit.

### Tâche 9 : envoi des notifications push

**Fichiers :** créer `web-api/push_sender.py`, `web-api/push_jobs.py`, tests `web-api/tests/test_push_sender.py` ; modifier `web-api/routes/lfg.py` (déclencheur), `web-api/health_watch.py` (alertes admin), `web-api/main.py` (tâche de la cloche).

**Interfaces :** `async def send_to_user(user_id: int, payload: dict) -> int` (nombre de livraisons ; supprime l'abonnement sur 404/410 ; jamais d'exception) ; `async def notify_lfg(post: dict) -> None` ; `async def poll_bell_once() -> int` ; `async def notify_admins(title: str, body: str) -> None`.

- [ ] Tests : l'auteur d'une annonce ne reçoit rien ; seuls les abonnés dont `lfg_games` contient le jeu reçoivent ; un abonnement qui répond 410 est supprimé et les autres reçoivent quand même ; `poll_bell_once` au premier passage fixe le curseur sans rien envoyer, puis n'envoie que les lignes nouvelles aux membres avec `bell` ; `notify_admins` n'atteint que `alerts=true` ET administrateur ; charge utile limitée à `{title, body, url}` avec `url` relative au site.
- [ ] Implémenter (envoi via `asyncio.to_thread`), brancher les trois déclencheurs. Commit.

### Tâche 10 : service worker et page « Notifications »

**Fichiers :** créer `web/public/sw.js`, `web/src/app/manifest.ts`, `web/src/app/[locale]/profil/notifications/page.tsx`, `web/src/components/account/push-settings.tsx`, tests `web/src/components/account/__tests__/push-settings.test.tsx` ; modifier `web/src/lib/api/*` (préférences, abonnements), la page `profil` (lien).

**Interfaces :** `isPushAvailable(win): "ok" | "insecure" | "unsupported" | "disabled"` ; `urlBase64ToUint8Array(key: string): Uint8Array`.

- [ ] Tests : sur une origine non sécurisée, le composant affiche « Disponible quand le site sera en HTTPS » et aucun bouton d'activation ; sans `enabled`, rien n'est proposé ; « Nouvelles annonces » est coché par défaut, « Cloche » décoché ; la case « Alertes d'administration » n'existe que pour un administrateur ; décocher un jeu envoie la liste mise à jour.
- [ ] Implémenter `sw.js` (affichage et clic qui ouvre l'URL relative reçue), le manifeste et la page. Lint, types, tests, commit.

### Tâche 11 : déploiement et clôture

**Fichiers :** modifier `compose.yml`, `.env.example`, `CLAUDE.md`, mémoire (`feedback_deployment.md`).

- [ ] Tests complets : `cd bot && pytest`, `cd web-api && pytest`, `cd web && npm test && npm run lint` ; tous verts.
- [ ] Sur le serveur : générer les clés VAPID dans le `.env` (sans les afficher), `git pull`, lancer `db/migrate.sh --dry-run` puis `db/migrate.sh`, `docker compose up --build -d bot web-api web`, vérifier les logs et `/health`.
- [ ] Vérifier dans le navigateur : `/jouer` (création, « Je viens », annulation d'une annonce de test, suppression), page « Notifications » (message HTTPS attendu). Provoquer une alerte contrôlée côté bot (arrêt bref de `web-api`) et constater le message puis le « rétabli ».
- [ ] Mettre à jour `CLAUDE.md` et la mémoire ; commit final et push.
