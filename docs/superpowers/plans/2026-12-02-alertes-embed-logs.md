# Alertes enrichies (embed, ping, logs joints) — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Toute alerte (bot, site, sauvegarde) part en embed, pingue `ALERT_PING_USER_ID` et joint un `logs-<service>-<date>.txt` nettoyé de tout secret.

**Architecture:** Un module pur `alert_format.py` (copie identique dans `bot/utils/` et `web-api/`, test d'identité comme pour `alerting.py`) fournit nettoyage, extraction des logs, embed et mention. Les trois services écrivent leurs logs dans un volume partagé `logs_data`. Chaque émetteur (bot : `channel.send`, web-api : webhook multipart, sauvegarde : `curl`) utilise ces briques.

**Tech Stack:** Python 3.11 (discord.py, httpx, pytest), sh/busybox, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-02-alertes-embed-logs-design.md`

## Global Constraints

- Ping : `ALERT_PING_USER_ID` (valeur de production `279205522970902528`) ; vide ou non numérique = aucun ping, aucune erreur. Seul cet identifiant peut être mentionné : `allowed_mentions` = `{"parse": [], "users": ["<ID>"]}`, jamais `parse` non vide.
- Ping sur : `bot_down`, `bot_still_down`, `web_api_down`, `web_api_still_down`, `errors`, `api_errors`, `backup_failed`, `backup_stale`. **Pas** sur `bot_recovered`, `web_api_recovered`, `backup_ok`.
- Fichier de logs : 300 lignes au plus, 256 Ko au plus, lignes tronquées à 2000 caractères, nommé `logs-<service>-<AAAAMMJJ-HHMM>.txt`. **Nettoyer d'abord, tronquer ensuite.** Échec du nettoyage → pas de fichier, l'embed dit « logs omis ».
- Limites Discord : description ≤ 4096, nom de champ ≤ 256, valeur ≤ 1024, ≤ 25 champs ; vide → « — ».
- Couleurs : rouge `0xE74C3C`, orange `0xE67E22`, vert `0x2ECC71`. Pied d'embed : « Hermes ».
- Rotation des logs : 5 Mo × 3 par service, dans `LOG_DIR` (défaut `/app/logs` ; `/logs` pour `backup`).
- Aucune alerte ne doit être perdue parce que les logs sont absents, illisibles ou que le volume n'est pas inscriptible : l'embed part seul.
- Les secrets ne figurent jamais dans le dépôt ; messages et commentaires en français ; notifications push aux admins inchangées.

## Review Focus

1. Secret coupé par la troncature ou par la lecture du fichier à un décalage : jamais de fragment qui ressort (Task 1).
2. Le nettoyage lève une exception : pas de fichier, pas de plantage, embed seul (Tasks 1, 3, 4, 5).
3. Volume de logs absent ou non inscriptible : le service démarre et l'alerte part (Tasks 2, 3, 4).
4. `@everyone` ou `<@&rôle>` dans une description ou dans des logs ne pingue personne, seule la mention de l'ID configuré passe (Tasks 1, 3, 4, 5).
5. `ALERT_PING_USER_ID` vide, `abc` ou `1; rm` : aucun ping, aucune erreur (Task 1).

**Lancer les tests Python** : `cd bot && python -m pytest tests/test_alert_format.py -q` (idem `web-api`). Si les dépendances manquent : `docker run --rm -v "$PWD/bot":/app -w /app python:3.11-slim sh -c "pip install -q -r requirements.txt -r requirements-dev.txt && python -m pytest tests -q"`. Le banc shell est `ci/test-backup.sh` (voir le plan précédent pour le lancer avec Docker).

---

### Task 1: Module `alert_format` (copie bot + web-api)

**Files:**
- Create: `bot/utils/alert_format.py`, `web-api/alert_format.py` (identiques), `bot/tests/test_alert_format.py`
- Commit aussi : la spec et ce plan.

**Interfaces (produces, utilisées par les Tasks 2 à 4) :**
- `SENSITIVE_ENV: tuple[str, ...]` = `DISCORD_TOKEN`, `BOT_API_TOKEN`, `BETTER_AUTH_SECRET`, `PG_PASSWORD`, `PGPASSWORD`, `ALERT_WEBHOOK_URL`, `DISCORD_CLIENT_SECRET`, `VAPID_PRIVATE_KEY`.
- `redact(text: str, env: Mapping[str, str] | None = None) -> str` : (1) remplace les valeurs littérales (≥ 6 caractères) des `SENSITIVE_ENV` présentes dans `env` (défaut `os.environ`), brutes et encodées en URL, par `[masqué]` ; (2) URL de webhook Discord → `[webhook masqué]` ; jeton Discord (`[MNO][\w-]{23,27}\.[\w-]{6,7}\.[\w-]{27,}`) → `[jeton masqué]` ; `Authorization`/`Cookie`/`Set-Cookie` : valeur → `[masqué]` ; `://user:pass@` → `://[masqué]@` ; `clé=valeur` / `clé: valeur` / `"clé": "valeur"` dont la clé contient password, passwd, pwd, secret, token, api_key, apikey, session → valeur `[masqué]` ; (3) e-mails → `[email masqué]` ; IPv4 publiques et IPv6 (≥ 5 groupes) → `[ip masquée]`, en gardant 10/8, 172.16/12, 192.168/16, 127/8, 169.254/16 et `fe80`/`fc`/`fd`/`::1`. Les identifiants Discord (snowflakes) restent.
- `tail_lines(text: str, n: int = 300, max_bytes: int = 262144, max_line: int = 2000) -> str`.
- `read_tail(path: str, max_bytes: int = 262144) -> str` : lit les derniers octets du fichier ; si la lecture commence au milieu du fichier, **jette la première ligne (partielle)** ; fichier absent/illisible → `""`.
- `prepare_logs(paths: Sequence[str], env=None) -> str | None` : pour chaque fichier, `read_tail`, entête `===== <nom> =====`, puis **`redact` sur l'ensemble avant `tail_lines`** ; `None` si `redact` lève ; `""` si aucun fichier lisible.
- `log_filename(service: str, now: datetime) -> str` → `logs-<service>-AAAAMMJJ-HHMM.txt` (heure de Paris).
- `KIND_STYLE: dict[str, tuple[int, bool]]` : kind → (couleur, ping) selon les Global Constraints (types : `bot_down`, `bot_still_down`, `bot_recovered`, `web_api_down`, `web_api_still_down`, `web_api_recovered`, `errors`, `api_errors`, `backup_failed`, `backup_stale`, `backup_ok`).
- `build_embed(title: str, description: str, color: int, fields: Sequence[tuple[str, str]], now: datetime, logs_omitted: bool = False) -> dict` : dict Discord (`title`, `description`, `color`, `fields` avec `inline: True`, `timestamp` ISO UTC, `footer`), tout texte passé par `redact` et borné ; `logs_omitted` ajoute le champ « Logs » = « omis (échec du nettoyage) ».
- `mention_for(kind: str, user_id: str | None) -> tuple[str, dict]` : `(contenu, allowed_mentions)` ; `("<@ID>", {"parse": [], "users": ["ID"]})` si le kind pingue et l'ID est numérique, sinon `("", {"parse": []})`.
- `setup_file_logging(service: str, directory: str | None = None) -> str | None` : voir Task 2 (même fichier).

- [ ] **Step 1: Écrire `bot/tests/test_alert_format.py`** avec ces tests, chacun avec ses assertions :
  - `test_les_copies_sont_identiques` : le contenu de `bot/utils/alert_format.py` est égal à celui de `web-api/alert_format.py`.
  - Corpus de canaris, un test par famille, `assert canari not in redact(ligne, env)` et la ligne garde son sens : URL de webhook `https://discord.com/api/webhooks/123456789012345678/AbCdEf-ghIJ_klMN0pqrstuvwx`, jeton `<24 caractères>.GabcDe.abcdefghijklmnopqrstuvwxyz1`, `Authorization: Bearer abc.def.ghi`, `Set-Cookie: sid=zzz; Path=/`, `postgresql://hermes:S3cr3t!@db:5432/x`, `password=hunter2`, `{"token": "abc123xyz"}`, `PGPASSWORD=foo-bar-baz`, `session: s3ss10n`, `jean.dupont@gmail.com`, `203.0.113.7`, `2001:db8:85a3:8d3:1319:8a2e:370:7348`.
  - `test_ip_privees_et_horodatages_conserves` : `10.0.0.5`, `172.19.0.4`, `192.168.1.2`, `12:34:56` ressortent intacts ; `test_snowflake_conserve` : `279205522970902528` reste.
  - `test_valeur_litterale_d_env_masquee_meme_sans_motif` : avec `BETTER_AUTH_SECRET` présent dans `env` et valant une chaîne de test unique (sans motif reconnaissable), une phrase qui la contient ne la contient plus après `redact`, y compris sous sa forme URL-encodée.
  - `test_secret_a_cheval_sur_la_limite_de_ligne` : une ligne de 1990 caractères suivie de `token=SECRETCOUPE1234` est nettoyée **avant** la troncature à 2000 : ni `SECRETCOUPE1234` ni un préfixe de 6 caractères ou plus n'apparaît dans `prepare_logs`.
  - `test_read_tail_jette_la_ligne_partielle` : fichier plus gros que `max_bytes` dont la première ligne lue commence au milieu d'un `password=…` : la sortie ne contient pas ce fragment ; `test_read_tail_fichier_absent` → `""`.
  - `test_tail_lines_respecte_les_plafonds` : 1000 lignes → 300 gardées, les dernières ; sortie ≤ 256 Ko ; une ligne de 5000 caractères est tronquée à 2000.
  - `test_prepare_logs_ferme_en_cas_d_echec` : avec `redact` remplacé par une fonction qui lève (monkeypatch), `prepare_logs` renvoie `None` et ne lève pas ; `test_prepare_logs_sans_fichier` → `""`.
  - `test_embed_respecte_les_limites_discord` : description de 10 000 caractères → ≤ 4096 ; 30 champs → 25 ; valeur vide → « — » ; un canari dans un champ est masqué ; `logs_omitted=True` ajoute le champ « Logs ».
  - `test_ping_selon_le_type` : `mention_for("bot_down", "279205522970902528")` → `("<@279205522970902528>", {"parse": [], "users": ["279205522970902528"]})` ; `mention_for("bot_recovered", …)`, `("backup_ok", …)` → `("", {"parse": []})`.
  - `test_ping_id_invalide` : `None`, `""`, `"abc"`, `"1; rm"` → `("", {"parse": []})`, sans exception.
  - `test_aucune_mention_dans_les_logs_ni_la_description` : `redact`/`build_embed` laissent `@everyone` en texte, et `mention_for` n'autorise jamais `everyone` ni `roles`.
  - `test_log_filename` : `log_filename("bot", datetime(2026,12,2,1,7,tzinfo=UTC))` → `logs-bot-20261202-0207.txt` (Paris, UTC+1).
- [ ] **Step 2: Lancer** `cd bot && python -m pytest tests/test_alert_format.py -q` — attendu : échec (module absent).
- [ ] **Step 3: Implémenter** `bot/utils/alert_format.py` selon les interfaces (stdlib seulement, aucun import interne), puis copier à l'identique dans `web-api/alert_format.py`. `setup_file_logging` est ajouté en Task 2 (les deux copies).
- [ ] **Step 4: Relancer** — attendu : tout vert.
- [ ] **Step 5: Commit** — `git add bot web-api docs/superpowers && git commit -m "feat(alertes): module alert_format (nettoyage, logs, embed, ping)"` (avec la ligne `Co-Authored-By`).

---

### Task 2: Logs fichier partagés (volume `logs_data`)

**Files:**
- Modify: `bot/utils/alert_format.py` + `web-api/alert_format.py` (`setup_file_logging`), `bot/main.py`, `web-api/main.py`, `bot/Dockerfile`, `web-api/Dockerfile`, `compose.yml` (volume `logs_data` : `bot` et `web-api` en `/app/logs`, `backup` en `/logs`), `bot/tests/test_alert_format.py`

**Interfaces:**
- Consumes : rien.
- Produces : `setup_file_logging(service: str, directory: str | None = None) -> str | None` : crée `<dir>/<service>.log` (`RotatingFileHandler`, 5 Mo × 3, format `%(asctime)s %(levelname)s %(name)s: %(message)s`), l'attache au logger racine **et** à `uvicorn`, `uvicorn.error`, `uvicorn.access` ; idempotent (un seul handler par fichier) ; `directory` défaut `os.getenv("LOG_DIR", "/app/logs")` ; renvoie le chemin, ou `None` avec un `warning` si le dossier n'est pas inscriptible (ne lève jamais). Convention : `bot.log` et `web-api.log`.

- [ ] **Step 1: Tests** : `setup_file_logging("t", tmp)` puis `logging.getLogger("x").warning("bonjour")` → la ligne est dans `tmp/t.log` ; deux appels → un seul handler et pas de ligne en double ; un message de `uvicorn.error` est aussi écrit ; dossier inscriptible refusé (chemin sous un fichier) → renvoie `None` sans lever. Nettoyer les handlers à la fin de chaque test.
- [ ] **Step 2: Lancer** — attendu : échec.
- [ ] **Step 3: Implémenter** dans les deux copies (rester identiques), puis appeler `setup_file_logging("bot")` au début de `main()` de `bot/main.py` et `setup_file_logging("web-api")` en haut de `web-api/main.py` (avant la création de `app`).
- [ ] **Step 4: Dockerfiles et compose** : dans chaque Dockerfile, créer `/app/logs` appartenant à `appuser` avant `USER appuser` (comme `/app/media`) ; ajouter `logs_data` aux `volumes:` du fichier et aux trois services (`/app/logs` pour `bot` et `web-api`, `/logs` pour `backup`).
- [ ] **Step 5: Relancer** les tests Python (suite complète du bot et de web-api : attendu vert) puis `docker compose -f compose.yml --env-file .env.example config -q` (attendu : code 0). Ne **pas** lancer `ci/compose-config.sh` en local (il écrase `.env`).
- [ ] **Step 6: Commit** — `feat(alertes): logs fichier partagés entre bot, web-api et backup`.

---

### Task 3: Émetteur du bot (embed + ping + fichier)

**Files:**
- Modify: `bot/utils/health_alerts.py`, `bot/cogs/system/health_watch.py`, `bot/tests/test_health_alerts.py`

**Interfaces:**
- Consumes : `alert_format` (Task 1), `bot.log` / `web-api.log` dans `LOG_DIR` (Task 2).
- Produces :
  - `check_web_api(url=..., timeout=5) -> HealthResult` où `HealthResult = NamedTuple(ok: bool, detail: str)` ; `detail` = « HTTP 200 en 12 ms », « HTTP 503 », ou le nom de la classe d'exception (« TimeoutError »).
  - `watch_step(tracker, ok, mono, now, send)` avec `send: Callable[[str, str], Awaitable[None]]` appelé `send(text, kind)` (kind ∈ `web_api_down`, `web_api_still_down`, `web_api_recovered`) ; `ok` reste un `bool` (le cog passe `result.ok`).
  - `async def send_alert(guild, text: str, *, kind: str | None = None, fields: Sequence[tuple[str, str]] = (), log_files: Sequence[str] = ()) -> None` : sans `kind`, comportement actuel (texte seul, sans mention) ; avec `kind`, `channel.send(content=<mention_for>, embed=discord.Embed.from_dict(build_embed(...)), file=<logs>, allowed_mentions=...)`. Salon : `alert_channel`, repli `admin_log_channel`. Ne lève jamais.
  - `DownTracker.fails` n'est pas ajouté : le cog compte lui-même les échecs consécutifs.
- Champs de l'embed (cog) : Service (`web-api`), Détecté à (HH:MM Paris), Échecs consécutifs, Dernier contrôle (`detail`), Version (`os.getenv("GIT_SHA", "inconnue")`). Fichiers joints : `web-api.log` + `bot.log` (alertes web-api), `bot.log` (erreurs en rafale).

- [ ] **Step 1: Tests** dans `bot/tests/test_health_alerts.py` (adapter les anciens appels de `send`/`check_web_api` ; les anciens tests de `send_alert` texte seul restent verts) :
  - `check_web_api` : réponse 200 → `ok=True` et `detail` commence par « HTTP 200 » ; 503 → `ok=False`, « HTTP 503 » ; exception → `ok=False`, `detail` = nom de la classe.
  - `send_alert(..., kind="web_api_down", ...)` avec un salon factice : `content == "<@279205522970902528>"` (avec `ALERT_PING_USER_ID` posé par monkeypatch), `embed` présent et titre contenant « web-api », `allowed_mentions` : `everyone is False`, `roles is False`, utilisateurs = seulement cet ID ; `kind="web_api_recovered"` → contenu vide.
  - Fichier joint : avec un `bot.log` contenant `token=CANARI123456` et un `DISCORD_TOKEN` d'environnement, le fichier envoyé s'appelle `logs-…txt`, contient les dernières lignes et **aucun canari** ; avec `redact` qui lève → pas de fichier, et le champ « Logs » de l'embed dit « omis » ; fichiers absents → alerte envoyée sans fichier.
  - `ALERT_PING_USER_ID` vide → contenu vide, pas d'erreur ; `channel.send` qui lève → pas de propagation (déjà testé, à conserver).
- [ ] **Step 2: Lancer** — attendu : échec.
- [ ] **Step 3: Implémenter** `HealthResult`, le nouveau `watch_step`, `send_alert` enrichi dans `bot/utils/health_alerts.py`, et adapter `bot/cogs/system/health_watch.py` : compteur d'échecs consécutifs, passage de `kind`, `fields` et `log_files` ; l'alerte « erreurs en rafale » utilise `kind="errors"`.
- [ ] **Step 4: Relancer** `cd bot && python -m pytest -q` — attendu : toute la suite verte.
- [ ] **Step 5: Commit** — `feat(alertes): le bot envoie ses alertes en embed avec ping et logs joints`.

---

### Task 4: Émetteur de web-api (webhook multipart)

**Files:**
- Modify: `web-api/discord_webhook.py`, `web-api/health_watch.py`, `web-api/tests/test_health_watch.py`

**Interfaces:**
- Consumes : `alert_format` (copie web-api), `bot.log` / `web-api.log` dans `LOG_DIR`.
- Produces :
  - `async def send_webhook(content: str = "", *, client=None, embed: dict | None = None, file: tuple[str, bytes] | None = None, kind: str | None = None) -> bool` : même contrat qu'avant (jamais d'exception ; `False` sans URL) ; sans `embed` ni `file`, le corps JSON existant est inchangé (`allowed_mentions: {"parse": []}`) ; avec `kind`, la mention vient de `mention_for(kind, os.getenv("ALERT_PING_USER_ID"))` ; avec `file`, requête `multipart/form-data` (`payload_json` + `files[0]` en `text/plain`).
  - `watch_step(tracker, alive, mono, now, send)` avec `send(text, kind)`.
  - `health_watch.last_check: dict` mis à jour par `bot_alive` : `{"heartbeat_age_s": int | None, "api_ok": bool | None}`.
- Champs de l'embed : Service (`bot`), Détecté à, Échecs consécutifs (compteur de la boucle), Dernier pouls (« il y a N s » ou « aucun »), API interne du bot (« répond » / « ne répond pas »), Version (`GIT_SHA`). Fichiers joints : `bot.log` + `web-api.log` (bot en panne), `web-api.log` (erreurs 5xx).

- [ ] **Step 1: Tests** (adapter `test_health_watch.py`, ceux de `send_webhook` texte seul restent verts) :
  - Avec `ALERT_PING_USER_ID` posé : `send_webhook("x", embed={...}, kind="bot_down")` → JSON posté contient `"content": "<@279205522970902528>"` et `allowed_mentions == {"parse": [], "users": ["279205522970902528"]}` ; `kind="bot_recovered"` → contenu vide, `{"parse": []}`.
  - Avec `file=("logs-web-api-….txt", b"…")` : la requête est `multipart` (`files` présent, `payload_json` sérialisé), l'URL du webhook n'apparaît dans aucun log capturé (`caplog`).
  - `bot_alive` met à jour `last_check` : pouls vieux de 400 s → `heartbeat_age_s == 400`, `api_ok` `None` ou `False` selon le cas ; base illisible → `None` inchangé.
  - Boucle d'alerte (via `_emit` / `watch_loop` simulée) : alerte bot en panne → un embed avec `kind="bot_down"`, un fichier dont le contenu est nettoyé (canari `BOT_API_TOKEN` absent) ; `redact` qui lève → pas de fichier, champ « Logs » « omis » ; fichiers de logs absents → embed seul ; `push_jobs.notify_admins` toujours appelé (test existant conservé).
- [ ] **Step 2: Lancer** — attendu : échec.
- [ ] **Step 3: Implémenter** dans `web-api/discord_webhook.py` (httpx, `files=`/`data=`) et `web-api/health_watch.py` (nouveau `watch_step`, `last_check`, `_emit(text, kind)` construisant embed, ping et fichier ; la boucle compte les échecs consécutifs).
- [ ] **Step 4: Relancer** `cd web-api && python -m pytest -q` — attendu : toute la suite verte.
- [ ] **Step 5: Commit** — `feat(alertes): web-api envoie ses alertes en embed avec ping et logs joints`.

---

### Task 5: Émetteur de la sauvegarde (shell)

**Files:**
- Modify: `backup/lib/alert.sh`, `backup/run.sh`, `ci/test-backup.sh`

**Interfaces:**
- Produces :
  - `redact_stream` (stdin → stdout, `sed` busybox) : mêmes règles que `redact` (webhook, jeton Discord, `Bearer`, `Authorization`/`Cookie`/`Set-Cookie`, `://user:pass@`, `clé=valeur` sensible, e-mails, IPv4 publiques) plus remplacement littéral de `$PGPASSWORD` et `$ALERT_WEBHOOK_URL` (échappés pour `sed`) ; code ≠ 0 si `sed` échoue.
  - `alert_embed <kind> <titre> <description> [fichier_logs]` : construit `payload_json` (un embed : couleur selon le kind, champs Service `backup`, Version `$GIT_SHA`, Heure ; contenu `<@ID>` seulement pour `backup_failed` et `backup_stale`, avec `allowed_mentions` `{"parse":[],"users":["ID"]}` ; `ALERT_PING_USER_ID` non numérique → pas de mention) ; avec un fichier : `redact_stream`, 300 dernières lignes, puis `curl --form-string payload_json=… -F "files[0]=@…;filename=logs-backup-AAAAMMJJ-HHMM.txt"` ; si le nettoyage échoue : envoi sans fichier et champ « Logs : omis (échec du nettoyage) » ; sans curl : envoi JSON simple. 0 si Discord a accepté ; l'URL n'est jamais écrite dans une sortie. `alert_send <texte>` reste inchangé.
  - `run.sh` : `run_once` écrit les sorties de ses étapes (dont l'erreur de `pg_dump`) dans `${LOG_DIR:-/logs}/backup.log` (repli : fichier temporaire si le dossier n'est pas inscriptible), les recopie sur la sortie standard, joint **le segment de cette exécution** aux alertes ; `backup.log` est ramené à ses 2000 dernières lignes quand il dépasse 1 Mo. `_step_fail <étape>` envoie `alert_embed backup_failed "Sauvegarde Hermes : échec" "Étape : <étape>" <segment>` ; l'alerte « OK » du dimanche utilise `backup_ok` ; l'alerte de démarrage « plus de 26 h » utilise `backup_stale`.

- [ ] **Step 1: Tests dans `ci/test-backup.sh`** (écouteur `nc` : prévoir de capturer toute la requête, en-têtes compris) :
  - `redact_stream` sur le corpus de canaris (webhook, jeton, `Bearer`, `Set-Cookie`, `postgresql://hermes:S3cr3t!@db/x`, `password=hunter2`, e-mail, IP publique `203.0.113.7`) : aucun canari en sortie ; IP privée `172.19.0.4` conservée ; `PGPASSWORD=zx9-unique` exporté puis la valeur litérale disparaît d'une phrase quelconque.
  - `alert_embed backup_failed …` avec `ALERT_PING_USER_ID=279205522970902528` et un fichier contenant `token=CANARI123456` : la requête capturée est `multipart/form-data`, contient `"content":"<@279205522970902528>"`, `"users":["279205522970902528"]`, `"parse":[]`, un `filename=logs-backup-`, et **ni `CANARI123456` ni l'URL du webhook**.
  - `alert_embed backup_ok …` → pas de `<@` dans la requête ; `ALERT_PING_USER_ID=abc` → pas de `<@`.
  - Nettoyage en échec (fonction `redact_stream` remplacée par `return 1`) : requête sans `files[0]` et contenant « omis ».
  - Échec réel de `run_once` (mauvais `PGPASSWORD`) : l'alerte capturée contient « dump-db », un fichier joint dont le contenu mentionne l'erreur `pg_dump` mais pas `faux` ; `${LOG_DIR}/backup.log` existe ; avec `LOG_DIR` non inscriptible, l'alerte part quand même.
  - Les tests existants (`alert_send` texte, `run_once`) restent verts ; adapter leurs assertions sur le texte de l'alerte si besoin (le texte « échec à l'étape dump-db » reste dans la description).
- [ ] **Step 2: Lancer** le banc — attendu : échec.
- [ ] **Step 3: Implémenter** `backup/lib/alert.sh` (`redact_stream`, `alert_embed`) et adapter `backup/run.sh`.
- [ ] **Step 4: Relancer** le banc complet — attendu : `OK`.
- [ ] **Step 5: Commit** — `feat(alertes): la sauvegarde envoie ses alertes en embed avec ping et logs joints`.

---

### Task 6: Configuration, déploiement et essais réels

**Files:**
- Modify: `compose.yml` (arguments de build `GIT_SHA` pour `bot`, `web-api`, `backup` ; `ALERT_PING_USER_ID` et `GIT_SHA` dans l'environnement ; `ALERT_PING_USER_ID` pour `bot` via `env_file` déjà présent), `bot/Dockerfile`, `web-api/Dockerfile`, `backup/Dockerfile` (`ARG GIT_SHA=inconnue` + `ENV GIT_SHA=$GIT_SHA`), `.env.example`, `CLAUDE.md`, mémoire (`feedback_deployment.md`)

**Interfaces:** consomme tout ce qui précède ; ne produit rien pour d'autres tâches.

- [ ] **Step 1: Configuration** : `build.args.GIT_SHA: ${GIT_SHA:-inconnue}` ; `.env.example` : `ALERT_PING_USER_ID=` (vide, commentaire : identifiant Discord à pinguer en cas d'alerte) et `# GIT_SHA : passé au build par le déploiement`. Valider avec `docker compose -f compose.yml --env-file .env.example config -q` (attendu : code 0, pas de « is not set »).
- [ ] **Step 2: Suites complètes** : tests du bot, de web-api (`python -m pytest -q`), et `ci/test-backup.sh` (attendu : tout vert).
- [ ] **Step 3: Documenter** dans `CLAUDE.md` (section Sauvegardes/alertes) : format des alertes, `ALERT_PING_USER_ID`, `GIT_SHA`, volume `logs_data` ; commit `feat(alertes): configuration et documentation`.
- [ ] **Step 4: Déployer** (carte blanche donnée par l'utilisateur pour cette fonctionnalité) : merger en fast-forward dans `main`, pousser, puis sur le serveur : `git pull`, ajouter `ALERT_PING_USER_ID=279205522970902528` au `.env` (heredoc quoté, sans afficher le `.env`), `GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build bot web-api backup`. Attendu : services `healthy`, `logs_data` rempli (`docker compose exec bot ls -la /app/logs`).
- [ ] **Step 5: Essais réels** (prévenir l'utilisateur : il sera pingué) : (a) `docker compose run --rm --no-deps -T -e BACKUP_ONCE=1 -e PGPASSWORD=faux backup` → alerte de sauvegarde avec embed, ping et `logs-backup-….txt` ; (b) arrêter `web-api` environ 4 minutes → alerte du bot avec embed, ping et fichier, puis « rétabli » sans ping ; (c) arrêter le bot environ 4 minutes → alerte de `web-api` avec embed, ping et fichier contenant les dernières lignes de `bot.log`, puis « rétabli ». Le contenu des fichiers est relu côté serveur (`docker compose exec`) avant d'affirmer qu'il est propre, et l'utilisateur confirme ce qu'il voit.
- [ ] **Step 6: Mémoire** : mettre à jour `feedback_deployment.md` (commande de déploiement avec `GIT_SHA`) et `project_chantiers_2026-12.md` (alertes enrichies livrées).
