# Sauvegarde automatique et alertes — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un conteneur `backup` sauvegarde chaque nuit la base et les médias, prouve que la sauvegarde se restaure, applique la rotation, copie hors serveur et alerte sur Discord ; les alertes de panne existantes sont branchées et testées.

**Architecture:** Scripts POSIX sh (`backup/`), une fonction par responsabilité dans `backup/lib/*.sh`, orchestrés par `backup/run.sh`. Image dérivée de `postgres:15-alpine` (même `pg_dump` que la base, `su-exec` et `initdb` pour le test de restauration). Tests shell dans `ci/test-backup.sh`, lançables en local et en CI, sur le modèle de `ci/test-migrate.sh`.

**Tech Stack:** sh (busybox), PostgreSQL 15 client/serveur, rclone, curl (repli wget), Docker Compose, GitLab CI.

**Spec:** `docs/superpowers/specs/2026-12-02-sauvegarde-alertes-design.md`

## Global Constraints

- Heure 03:30 `Europe/Paris` (`BACKUP_TIME`), rétention 7 quotidiennes / 4 hebdomadaires / 6 mensuelles (`KEEP_DAILY`, `KEEP_WEEKLY`, `KEEP_MONTHLY`).
- Médias montés en **lecture seule** ; sauvegardes dans `./backups` sur l'hôte (ignoré par git).
- `.last_success` écrit seulement si dump, archive médias et test de restauration ont réussi.
- Alertes : POST sur `ALERT_WEBHOOK_URL`, **sans mention** ; message « OK » le dimanche seulement ; l'URL du webhook ne figure jamais dans une sortie, un fichier du dépôt ou un commit.
- Pas de `env_file` pour `backup` (seules les variables nécessaires, comme le fait `web`).
- Messages et commentaires en français ; `ci/compose-config.sh` doit rester vert (toute variable de `compose.yml` sans défaut figure dans `.env.example`).
- Serveur : `ubuntu@192.168.10.230`, `~/Hermes-v2` ; toute action sur le serveur est confirmée par l'utilisateur avant d'être faite.

## Review Focus

1. Dossier de médias vide : l'archive est créée et valide, la sauvegarde réussit (Task 2).
2. Copie externe avec un dossier local vide ou sans dump : rien n'est supprimé à distance (Task 3).
3. Dump interrompu ou base injoignable : aucun fichier au nom final ni fichier `.tmp` ne reste (Task 2).
4. L'URL du webhook n'apparaît dans aucune sortie, même en échec (Task 1).
5. Redémarrage du conteneur autour de l'heure prévue : pas de sauvegarde en double, et rattrapage si la nuit a été manquée (Task 4).

**Lancer les tests en local** (Docker) :

```
docker network create hbt
docker run -d --name hbt-db --network hbt -e POSTGRES_USER=hermes -e POSTGRES_PASSWORD=x -e POSTGRES_DB=hermes postgres:15-alpine
docker run --rm --network hbt -v "$PWD":/src -w /src -e PGHOST=hbt-db -e PGUSER=hermes -e PGPASSWORD=x -e PGDATABASE=hermes postgres:15-alpine sh -c "apk add --no-cache curl rclone >/dev/null && sh ci/test-backup.sh"
```

Nettoyage : `docker rm -f hbt-db; docker network rm hbt`. En CI, `rclone` est absent : les tests d'offsite se sautent avec un message (décision de l'assistant : pas d'accès `apk` garanti sur le runner).

---

### Task 1: Alerte, rotation, banc de test, job CI

**Files:**
- Create: `backup/lib/alert.sh`, `backup/lib/rotate.sh`, `ci/test-backup.sh`
- Modify: `.gitlab/ci/quality.yml` (job `backup:test`, copie du job `db:schema` : même image épinglée, service `db`, mêmes variables `PG*`, `script: ci/test-backup.sh`)
- Commit aussi : la spec et ce plan (`docs/superpowers/`)

**Interfaces:**
- Produces (fonctions à sourcer) :
  - `alert_send <texte>` : 0 si le webhook a accepté ; 1 sinon (`ALERT_WEBHOOK_URL` vide, réseau, refus). Corps JSON `{"content":…,"allowed_mentions":{"parse":[]}}`. curl si présent, sinon `wget`. N'écrit jamais l'URL ; en échec, une ligne « webhook injoignable » sur stderr.
  - `rotate_keep <dossier> <préfixe> <n>` : garde les `n` fichiers `<préfixe>*` les plus récents (tri par nom décroissant), supprime les autres ; dossier absent = 0, rien supprimé.
  - `promote_copy <fichier> <dossier_dest>` : crée le dossier, copie sans toucher l'original.
- `ci/test-backup.sh` : `set -eu`, fonction `fail()`, répertoire temporaire nettoyé par `trap`, écouteur HTTP factice par `nc -l -p <port>` (réponse `HTTP/1.1 204 No Content`), variable `LIB=backup/lib`.

- [ ] **Step 1: Écrire les tests dans `ci/test-backup.sh`** (rotation puis alerte), avec ces assertions :
  - 10 fichiers `db-202612NN-0330.sql.gz` (NN=01..10) + 3 `media-…` ; `rotate_keep d db- 7` → il reste exactement `db-…04` à `db-…10`, les 3 `media-` intacts ; avec 3 fichiers et `n=7` → aucun supprimé ; dossier inexistant → code 0.
  - `promote_copy` : le dossier de destination est créé, la copie est identique, l'original existe encore.
  - `alert_send` sans `ALERT_WEBHOOK_URL` → code 1. Avec `ALERT_WEBHOOK_URL=http://127.0.0.1:18080/SECRETTOKEN` et l'écouteur : code 0, la requête capturée contient le texte et `"allowed_mentions":{"parse":[]}`, et la sortie standard + erreur de `alert_send` **ne contient pas** `SECRETTOKEN`. Avec une URL fermée (port sans écouteur) → code 1, toujours sans `SECRETTOKEN` dans les sorties.
- [ ] **Step 2: Lancer** `sh ci/test-backup.sh` — attendu : échec (fonctions absentes).
- [ ] **Step 3: Implémenter** `alert.sh` et `rotate.sh` selon les interfaces ci-dessus.
- [ ] **Step 4: Relancer** — attendu : « OK » final, code 0.
- [ ] **Step 5: Ajouter le job CI `backup:test`** (stage `test`, `needs: []`).
- [ ] **Step 6: Commit** — `git add backup ci .gitlab docs/superpowers && git commit -m "feat(backup): alerte, rotation et banc de test"` (avec la ligne `Co-Authored-By` de l'attribution).

---

### Task 2: Dump, archive des médias, test de restauration

**Files:**
- Create: `backup/lib/dump.sh`, `backup/lib/verify.sh`
- Modify: `ci/test-backup.sh`

**Interfaces:**
- Consumes : variables `PG*` (connexion par `PGPASSWORD`, jamais dans une URL) ; `MEDIA_DIR` (défaut `/data/media`).
- Produces :
  - `dump_db <fichier.sql.gz>` : `pg_dump --no-owner --no-acl | gzip` vers `<fichier>.tmp`, `gzip -t`, puis `mv` ; 0 ou non-zéro, **jamais** de fichier au nom final ni de `.tmp` restant en cas d'échec.
  - `dump_media <fichier.tar.gz>` : même schéma tmp + `mv` ; un `MEDIA_DIR` vide donne une archive valide.
  - `verify_db_dump <fichier.sql.gz>` : cluster jetable (`su-exec postgres initdb` + `pg_ctl`, socket unix seulement, port 55432, dossier `mktemp -d` ; sans `su-exec`/root, exécution directe), recharge le dump, puis compare avec la base vivante : même nombre de tables du schéma `public`, et toute table dont le compte vivant est > 0 a un compte restauré > 0. Le cluster est arrêté et supprimé dans tous les cas (`trap`). 0 = restaurable.
  - `verify_media_archive <fichier.tar.gz>` : `tar -tzf` sans erreur.

- [ ] **Step 1: Tests** (base `backup_test` créée par le test avec `a` = 3 lignes, `b` = vide ; `PGDATABASE=backup_test` pour la suite) :
  - `dump_db` → fichier présent, `gzip -t` OK, aucun `*.tmp` dans le dossier ; avec `PGHOST=hote-inexistant` → code ≠ 0, dossier vide (Review Focus 3) ; avec `PGPASSWORD=faux` → idem.
  - `dump_media` sur dossier vide → `tar -tzf` OK (Review Focus 1) ; avec un fichier `x.png` → listé dans l'archive.
  - `verify_db_dump` sur un dump sain → 0 et **aucun** dossier de cluster restant ; sur un `.gz` valide mais contenant du texte non-SQL → ≠ 0 et aucun dossier restant ; après `CREATE TABLE c(i int)` dans la base vivante, le dump pris avant → ≠ 0 (nombre de tables différent).
  - `verify_media_archive` sur une archive tronquée de moitié → ≠ 0.
- [ ] **Step 2: Lancer** — attendu : échec (fonctions absentes).
- [ ] **Step 3: Implémenter** `dump.sh` et `verify.sh`.
- [ ] **Step 4: Relancer** — attendu : tout vert.
- [ ] **Step 5: Commit** — `feat(backup): dump, archive des médias et test de restauration`.

---

### Task 3: Copie externe et restauration manuelle

**Files:**
- Create: `backup/lib/offsite.sh`, `backup/restore.sh`, `docs/ops/restauration.md`
- Modify: `ci/test-backup.sh`

**Interfaces:**
- Consumes : `BACKUP_DIR` (défaut `/backups`).
- Produces :
  - `offsite_sync` : `RCLONE_REMOTE` vide → ligne « copie externe désactivée », code 0. Sinon, refuse (code 1, rclone non appelé) s'il n'existe aucun `$BACKUP_DIR/daily/db-*.sql.gz` ; sinon `rclone sync "$BACKUP_DIR" "$RCLONE_REMOTE" --exclude ".last_success"` (le miroir suit la rotation locale).
  - `restore.sh db <fichier.sql.gz> <base_cible>` : crée `<base_cible>` (échoue si elle existe) et y charge le dump. `restore.sh media <archive.tar.gz> <dossier>` : extrait (échoue si le dossier n'est pas vide). Ne remplace jamais rien d'existant.

- [ ] **Step 1: Tests** (offsite sautés si `rclone` absent, avec message ; la « remote » est un dossier local) :
  - Dossier avec un dump : après `offsite_sync`, la remote contient les mêmes fichiers ; après `rotate_keep` qui retire un fichier local, un second `offsite_sync` le retire aussi de la remote.
  - Dossier local **sans dump** et remote déjà remplie : `offsite_sync` → ≠ 0 et la remote est **intacte** (Review Focus 2). Remote vide (`RCLONE_REMOTE` non défini) → 0.
  - `restore.sh db` vers `restore_test` : même nombre de tables que la source ; relancé vers le même nom → ≠ 0. `restore.sh media` vers un dossier non vide → ≠ 0, vers un dossier vide → fichier retrouvé.
- [ ] **Step 2: Lancer** — attendu : échec.
- [ ] **Step 3: Implémenter** `offsite.sh` et `restore.sh`.
- [ ] **Step 4: Rédiger `docs/ops/restauration.md`** : choisir le fichier ; arrêter `bot`, `web-api`, `web` ; restaurer vers une base neuve ; vérifier ; basculer (`ALTER DATABASE … RENAME` ou `PG_DB`) ; redémarrer ; restaurer les médias dans le volume ; récupérer un fichier depuis la copie externe.
- [ ] **Step 5: Relancer** — attendu : tout vert.
- [ ] **Step 6: Commit** — `feat(backup): copie externe rclone et restauration manuelle`.

---

### Task 4: Orchestrateur, image, service compose

**Files:**
- Create: `backup/run.sh`, `backup/Dockerfile`, `backup/config/.gitkeep`
- Modify: `compose.yml` (service `backup`), `.env.example` (`RCLONE_REMOTE=` ; `BACKUP_TIME`, `KEEP_*` en commentaire), `.gitignore` (`/backups/`, `/backup/config/rclone.conf`), `ci/test-backup.sh`

**Interfaces:**
- Consumes : toutes les fonctions des Tasks 1 à 3.
- Produces :
  - `clock_fmt <format>` : `date` formaté sur `BACKUP_NOW_EPOCH` s'il est défini, sinon sur l'heure réelle (sert aux tests).
  - `run_once` : étapes `dump-db`, `dump-media`, `verify`, puis écriture de `.last_success`, promotion (dimanche → `weekly/`, 1er du mois → `monthly/`), rotation 7/4/6, `offsite_sync` (étape `offsite`, son échec alerte sans annuler `.last_success`). Fichiers `db-AAAAMMJJ-HHMM.sql.gz` et `media-AAAAMMJJ-HHMM.tar.gz`. Au premier échec : `alert_send "⚠️ Sauvegarde Hermes : échec à l'étape <étape>"`, retour ≠ 0, `.last_success` intact. Le dimanche, succès : `alert_send "✅ Sauvegardes Hermes OK (<taille>)"`.
  - `needs_catchup <epoch_dernier_succès|""> <epoch_maintenant>` : 0 si aucune sauvegarde réussie ce jour (jour de `BACKUP_TIME`) alors que l'heure est passée, ou si `.last_success` est absent.
  - `main` : `BACKUP_ONCE=1` → `run_once` puis sortie avec son code. Sinon : au démarrage, alerte « nuit manquée » si `.last_success` a plus de 26 h, rattrapage immédiat si `needs_catchup`, puis boucle (`sleep` jusqu'à la prochaine `BACKUP_TIME`, `TZ` du conteneur).
- Service compose : `build: ./backup`, `restart: unless-stopped`, `depends_on: db (service_healthy)`, volumes `media_data:/data/media:ro`, `./backups:/backups`, `./backup/config:/config:ro` avec `RCLONE_CONFIG=/config/rclone.conf` (décision de l'assistant : fichier de config monté plutôt que des `RCLONE_CONFIG_*` dans `.env`, car le nom du backend (SFTP, SMB, S3) n'est pas connu et cela évite `env_file`). Environnement explicite : `PGHOST=db`, `PGUSER=${PG_USER}`, `PGPASSWORD=${PG_PASSWORD}`, `PGDATABASE=${PG_DB}`, `ALERT_WEBHOOK_URL=${ALERT_WEBHOOK_URL:-}`, `RCLONE_REMOTE=${RCLONE_REMOTE:-}`, `TZ=Europe/Paris`, `BACKUP_TIME=${BACKUP_TIME:-03:30}`, `KEEP_DAILY/WEEKLY/MONTHLY` avec leurs défauts. Healthcheck : `.last_success` existe et a moins de 1560 minutes (`find -mmin -1560`), `interval: 1h`, `start_period: 15m`.
- Dockerfile : `FROM` la même image `postgres:15-alpine@sha256:71280c83…` que `db:schema` ; `apk add --no-cache rclone curl tzdata` ; scripts copiés dans `/opt/backup` ; `ENTRYPOINT ["/opt/backup/run.sh"]` ; reste `root` (nécessaire à `su-exec`).

- [ ] **Step 1: Tests** (`BACKUP_ONCE=1`, `BACKUP_DIR` et `MEDIA_DIR` temporaires, écouteur factice) :
  - Mardi courant (`BACKUP_NOW_EPOCH`) : `daily/` contient un `db-…` et un `media-…`, `.last_success` existe, `weekly/` et `monthly/` absents, **aucune** requête reçue par l'écouteur.
  - Dimanche : `weekly/` contient les deux fichiers, l'écouteur reçoit « Sauvegardes Hermes OK ». Un 1er du mois : `monthly/` rempli.
  - `PGPASSWORD=faux` : code ≠ 0, l'écouteur reçoit « échec à l'étape dump-db », `.last_success` non créé (ou inchangé s'il préexistait).
  - 9 exécutions sur 9 jours consécutifs : `daily/` garde 7 `db-` et 7 `media-`.
  - `needs_catchup` avec `TZ=UTC`, `BACKUP_TIME=03:30` : aucun succès → 0 ; succès d'aujourd'hui 03:30 et maintenant 04:00 → ≠ 0 ; succès d'hier et maintenant 03:00 aujourd'hui → ≠ 0 ; succès d'hier et maintenant 04:00 aujourd'hui → 0 (Review Focus 5).
- [ ] **Step 2: Lancer** — attendu : échec.
- [ ] **Step 3: Implémenter** `run.sh` (calcul de l'attente avec `date -d` compatible busybox), Dockerfile, service compose, `.env.example`, `.gitignore`.
- [ ] **Step 4: Relancer le banc de test** — attendu : tout vert.
- [ ] **Step 5: Vérifier la stack** : `sh ci/compose-config.sh` (attendu : code 0, pas de « is not set »), `docker compose build backup`, puis un essai réel contre la base du `compose` local si disponible (`docker compose run --rm -e BACKUP_ONCE=1 backup`) ; vérifier `./backups/daily/` et `.last_success`.
- [ ] **Step 6: Commit** — `feat(backup): service backup (sauvegarde nocturne, rotation, alertes)`.

---

### Task 5: Nettoyage, mise en service, alertes de panne

**Files:**
- Modify: `CLAUDE.md` (courte section « Sauvegardes » : où sont les fichiers, `docs/ops/restauration.md`, `ci/test-backup.sh`)
- Supprimer (non versionnés, ignorés par git) : `saucisseland_backup_20251209_194526.sql`, `saucisseland_dump_20251209_193443.sql`, `saucisseland_dump_20251209_193443.sql.gz`, `saucisseland_dump_20260519_221356.sql`, `saucisseland_dump_complete_20251209_193804.sql` à la racine.

Étapes sur le serveur : demander confirmation à l'utilisateur avant chacune ; ne jamais écrire l'URL du webhook ailleurs que dans le `.env` du serveur.

- [ ] **Step 1: Lister puis supprimer** les cinq dumps (`ls -la saucisseland_*` d'abord ; `git status` doit rester propre). Ne pas toucher `sent_articles_cache.json` (versionné).
- [ ] **Step 2: Documenter** dans `CLAUDE.md`, commit `docs: sauvegardes et restauration`.
- [ ] **Step 3: Pousser sur `main`, puis sur le serveur** (`ssh ubuntu@192.168.10.230`, `~/Hermes-v2`) : `git pull`.
- [ ] **Step 4: Renseigner `ALERT_WEBHOOK_URL`** dans le `.env` du serveur avec l'URL fournie par l'utilisateur dans la conversation (heredoc à délimiteur quoté `'EOF'`, jamais de backticks dans un heredoc non quoté) ; vérifier avec `grep -c '^ALERT_WEBHOOK_URL=https' .env` (attendu : 1, sans afficher la valeur).
- [ ] **Step 5: Démarrer** : `docker compose up -d --build backup web-api` (recharge aussi `web-api` pour qu'il lise le webhook). Attendu : le conteneur `backup` lance une première sauvegarde (pas de `.last_success`), `docker compose logs backup` montre les étapes sans erreur, `./backups/daily/` contient `db-…sql.gz` et `media-…tar.gz`, `docker compose ps backup` passe `healthy`.
- [ ] **Step 6: Test d'alerte de panne** (prévenir l'utilisateur : coupure du bot d'environ 4 minutes, à faire à une heure calme) : `docker compose stop web-api`, attendre ≈ 4 min → alerte du bot dans `alert_channel` ; `docker compose start web-api` → message « rétabli ». Puis `docker compose stop bot`, attendre ≈ 4 min → alerte de `web-api` via le webhook ; `docker compose start bot` → « rétabli ». Noter les horaires et ce qui est arrivé.
- [ ] **Step 7: Test d'alerte de sauvegarde** : `docker compose run --rm -e BACKUP_ONCE=1 -e PGPASSWORD=faux backup` → message « échec à l'étape dump-db » dans le salon d'alertes, et le `.last_success` réel inchangé.
- [ ] **Step 8: Copie externe (facultatif, hors chemin critique)** : quand l'utilisateur a les détails de son NAS, créer `backup/config/rclone.conf` sur le serveur (remote nommée `offsite`), renseigner `RCLONE_REMOTE=offsite:hermes` dans `.env`, relancer `backup` et vérifier la présence des fichiers sur le NAS.
- [ ] **Step 9: Mettre à jour la mémoire** : déploiement / état du chantier 1 (sauvegarde en service, restent la copie NAS et la suite du plan en 8 chantiers).
