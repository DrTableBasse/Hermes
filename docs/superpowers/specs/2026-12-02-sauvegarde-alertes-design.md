# Sauvegarde automatique et alertes — design

Date : 2026-12-02. Chantier 1 sur 8 du plan « engagement, communauté, modération, technique ».

## Intention

Protéger la base PostgreSQL et les médias avant d'ajouter des fonctionnalités (chaque chantier
suivant ajoute des tables et des fichiers). Aujourd'hui : aucune sauvegarde automatique, un script
manuel hors dépôt (`~/bin/hermes-backup.sh`), et les médias (`media_data`) ne sont sauvegardés nulle
part. Les alertes de panne sont codées mais `ALERT_WEBHOOK_URL` n'est pas renseignée sur le serveur.

## Objectifs

- Sauvegarde nocturne de la base **et** des médias, sans intervention.
- Rotation : 7 quotidiennes, 4 hebdomadaires, 6 mensuelles.
- Preuve que la sauvegarde est restaurable : test de restauration automatique.
- Copie hors serveur (NAS d'abord ; S3, B2 ou R2 plus tard sans changer le code).
- Alerte Discord si une sauvegarde échoue ou manque.
- Alertes de panne existantes branchées et testées sur une vraie panne.
- Anciens dumps SQL du dépôt supprimés.

## Non-objectifs

- Restauration à un instant précis (WAL/PITR) : une sauvegarde par nuit suffit à cette échelle.
- Chiffrement des sauvegardes : la copie NAS reste chez l'utilisateur. Le chiffrement rclone (`crypt`)
  est recommandé au passage vers B2/R2 (hors périmètre ici).
- Interface web pour restaurer : la restauration est un script documenté.

## Anti-objectif

Une sauvegarde qui « réussit » sans être restaurable, ou qui échoue en silence.

## Approches considérées

- **A. Conteneur `backup` dans `compose.yml` (retenue)** : versionné, déployé avec la stack, couvre
  base + médias + copie externe + test de restauration.
- B. Cron sur l'hôte : plus simple, mais hors dépôt (perdu si le serveur est refait), sans test.
- C. Image toute faite `postgres-backup-local` : rotation seulement, ni médias, ni test, ni copie.

L'utilisateur a choisi A.

## Design

**Service `backup`** (`backup/Dockerfile`, base `postgres:15-alpine` pour avoir un `pg_dump` de la
même version, plus `rclone`, `curl`, `tzdata`). `restart: unless-stopped`, réseau `hermes`,
`depends_on: db (healthy)`. Montages : `media_data` en **lecture seule**, `./backups` (hôte,
ignoré par git) en écriture. Variables : `PG_*` (déjà dans `.env`), `ALERT_WEBHOOK_URL`, `TZ`.

**Cycle** (script shell `backup/run.sh`, boucle qui attend 03:30 Europe/Paris) :
1. `pg_dump | gzip` → `backups/daily/db-AAAAMMJJ-HHMM.sql.gz`.
2. `tar czf` des médias → `backups/daily/media-AAAAMMJJ-HHMM.tar.gz`.
3. **Test de restauration** : cluster Postgres jetable dans `/tmp`, rechargement du dump,
   vérification que le nombre de tables égale celui de la base vivante et que les tables clés ne sont
   pas vides ; `tar -tzf` pour l'archive des médias. Le cluster jetable est détruit ensuite.
4. Promotion : le dimanche, copie dans `weekly/` ; le 1er du mois, copie dans `monthly/`.
5. Rotation : on garde 7 / 4 / 6 fichiers par type.
6. Copie externe si `RCLONE_REMOTE` est défini : `rclone copy` du dossier, puis suppression distante
   alignée sur la rotation locale. Config rclone entièrement par variables d'environnement
   (`RCLONE_CONFIG_*`), donc secrets dans `.env`, rien dans le dépôt.
7. Écriture de `backups/.last_success` (horodatage) seulement si les étapes 1 à 3 ont réussi.

**Alertes de sauvegarde** : POST sur `ALERT_WEBHOOK_URL` (sans mention) si une étape échoue, avec
l'étape en cause. Un message « sauvegardes OK » le dimanche seulement, pour prouver que le circuit
est vivant sans bruit quotidien. Au démarrage du conteneur, si `.last_success` a plus de 26 h, alerte
« nuit manquée ». Le `healthcheck` du conteneur échoue dans le même cas, donc `docker compose ps` le
montre. Limite connue : si le serveur entier est éteint, aucune alerte ne part (le watchdog existant
du bot ne couvre pas ce cas).

**Restauration** : `backup/restore.sh <fichier>` et `docs/ops/restauration.md` (étapes, arrêt de
`bot`/`web-api`, rechargement, redémarrage).

**Alertes de panne existantes** : renseigner `ALERT_WEBHOOK_URL` dans le `.env` du serveur (jamais
dans le dépôt), ajouter la variable à `compose.yml` pour `backup` (elle y est déjà pour `web-api`),
puis tester : arrêter `bot` puis `web-api` un instant et vérifier « panne » puis « rétabli ».

**Nettoyage** : supprimer les cinq `saucisseland_*.sql(.gz)` locaux de la racine (ignorés par git,
dont le plus récent date du 2026-05-19).

**Tests** : `ci/test-backup.sh` lance le service contre un Postgres jetable : fichiers produits,
rotation (jeu de fichiers factices), test de restauration réussi, et échec attendu sur un dump
corrompu avec alerte (webhook factice local).

## Décisions de l'assistant (à vérifier)

- Heure 03:30 Europe/Paris ; rétention 7/4/6 (ajustable par variables).
- Le conteneur utilise l'utilisateur PG existant. Un rôle lecture seule serait plus propre ; reporté.
- Message hebdomadaire « OK » le dimanche, pas de message quotidien.
- Les dumps locaux sont dans `./backups` sur l'hôte, pas dans un volume Docker, pour les retrouver
  facilement.

## Reste au réalisateur

Choix exact de la commande de promotion/rotation, format des messages Discord, nom des variables
rclone pour le NAS (SFTP ou SMB selon ce que le NAS expose ; à confirmer avec l'utilisateur au
moment de configurer la copie externe).
