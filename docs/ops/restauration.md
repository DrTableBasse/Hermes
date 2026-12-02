# Restaurer une sauvegarde

Les sauvegardes sont dans `~/Hermes-v2/backups/` sur le serveur (`daily/`, `weekly/`, `monthly/`) :
`db-AAAAMMJJ-HHMM.sql.gz` (base) et `media-AAAAMMJJ-HHMM.tar.gz` (médias). Une copie existe sur la
destination `RCLONE_REMOTE` si elle est configurée.

`backup/restore.sh` **ne remplace jamais rien** : il restaure vers une base neuve ou un dossier vide.
On bascule ensuite soi-même, après avoir vérifié.

## Base de données

1. Choisir le fichier (le plus récent `daily/db-…` sauf besoin de remonter plus loin). Si le serveur
   a été refait, récupérer d'abord le fichier depuis la copie externe (`rclone copy offsite:hermes/daily/<fichier> .`).
2. Arrêter ce qui écrit dans la base : `docker compose stop bot web-api web`.
3. Restaurer vers une base neuve :
   `docker compose run --rm --no-deps --entrypoint /opt/backup/restore.sh backup db /backups/daily/<fichier> hermes_restored`
4. Vérifier : `docker compose exec db psql -U "$PG_USER" -d hermes_restored -c '\dt'` et quelques `SELECT count(*)`.
5. Basculer :
   `docker compose exec db psql -U "$PG_USER" -d postgres -c 'ALTER DATABASE hermes RENAME TO hermes_old' -c 'ALTER DATABASE hermes_restored RENAME TO hermes'`
   (ou changer `PG_DB` dans `.env`).
6. Redémarrer : `docker compose up -d`. Supprimer `hermes_old` quand tout est confirmé.

## Médias

`docker compose run --rm --no-deps -v media_restored:/restore --entrypoint /opt/backup/restore.sh backup media /backups/daily/<archive> /restore`
puis copier le contenu du volume `media_restored` dans `media_data` (le volume utilisé par `bot` et `web-api`)
quand ceux-ci sont arrêtés.

## Après une restauration

- Les migrations sont déjà dans la base restaurée : `db/migrate.sh --status` doit tout montrer appliqué.
- La nuit suivante, le conteneur `backup` repart normalement ; il envoie une alerte s'il échoue.
