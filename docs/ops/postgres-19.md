# Passer la base de PostgreSQL 15 à 19

Les fichiers d'une base 15 ne sont pas lisibles par la 19, et l'image 18+ range les données ailleurs.
Les données passent donc par une copie dans un volume neuf, `hermes-postgres19`. L'ancien volume n'est
pas modifié. Compter quelques minutes de coupure.

Tant que ce volume n'existe pas, `docker compose up` refuse de démarrer : c'est voulu, pour ne jamais
repartir sur une base vide.

## Sur le serveur, dans `~/Hermes-v2`

1. La base 15 tourne (`docker compose ps db`) et la sauvegarde de la nuit est présente (`ls backups/daily`).
   **Noter la version qui tourne** (`git rev-parse HEAD`), puis `git pull`, **sans** `docker compose up`.
2. `sh db/upgrade-postgres.sh` : arrête bot, web-api, web et backup, copie la base, la recharge en 19 et
   compare le nombre de lignes de chaque table. En cas d'échec, il supprime le volume neuf.
3. Démarrer la base, appliquer les migrations en attente, puis le reste :

   ```sh
   docker compose up -d --wait db &&
   PSQL="docker compose exec -T db psql -q -v ON_ERROR_STOP=1 -U hermes -d hermes" sh db/migrate.sh &&
   GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build
   ```

4. Vérifier le site, les journaux du bot (`docker compose logs --tail 100 bot`), une commande Discord,
   puis lancer une sauvegarde : `docker compose exec -e BACKUP_ONCE=1 backup /opt/backup/run.sh`.

## Revenir en arrière

```sh
git checkout <version notée à l'étape 1> &&
docker compose up -d --build &&
docker volume rm hermes-postgres19
```

L'ancien volume repart tel quel ; ce qui a été écrit après la bascule est perdu. **La suppression du
volume neuf est obligatoire** : sinon un déploiement ultérieur repartirait sur la base figée au jour de
la bascule. Pour retenter : `git switch main`, puis toute la procédure depuis le début.

## Une fois tout confirmé

Supprimer la copie `avant-pg19-*.sql` (données réelles) et, quelques semaines plus tard, l'ancien volume
(`docker volume ls`, nom finissant par `postgres_data`).

## Installation neuve

`docker volume create hermes-postgres19`, puis `docker compose up -d`.
