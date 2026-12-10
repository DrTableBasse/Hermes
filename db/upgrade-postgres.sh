#!/bin/sh
# Passe la base de PostgreSQL 15 à 19 : copie les données dans un volume neuf, sans toucher à l'ancien.
# À lancer depuis la racine du dépôt, après « git pull » et AVANT « docker compose up », l'ancienne base
# tournant encore. Arrête les services qui écrivent ; le site est coupé jusqu'au « up » qui suit.
# Procédure complète et retour arrière : docs/ops/postgres-19.md (l'ancien volume reste intact).
# Variables (pour les essais) : COMPOSE, PG_VOLUME, PG_IMAGE.
set -eu

COMPOSE=${COMPOSE:-docker compose}
PG_VOLUME=${PG_VOLUME:-hermes-postgres19}
PG_IMAGE=${PG_IMAGE:-postgres:19-alpine}
TMP=hermes-pg-migration
DUMP="avant-pg19-$(date +%Y%m%d-%H%M).sql"

fail() { echo "ÉCHEC : $*" >&2; exit 1; }
old() { $COMPOSE exec -T db sh -c "$1"; }
new() { docker exec -i "$TMP" sh -c "$1"; }
# Nombre de lignes de chaque table, pour comparer l'ancienne base et la nouvelle.
COUNTS="SELECT format('%I.%I', schemaname, tablename),
  (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM %I.%I', schemaname, tablename), false, true, '')))[1]::text
  FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1"
ASK='psql -qtA -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'

version=$(old 'psql -qtA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SHOW server_version_num"') ||
  fail "l'ancienne base ne répond pas : elle doit tourner (docker compose ps)."
case "$version" in 15????) ;; *) fail "version inattendue ($version) : ce script part d'une base 15." ;; esac
docker volume inspect "$PG_VOLUME" >/dev/null 2>&1 &&
  fail "le volume $PG_VOLUME existe déjà. Après un essai raté : docker rm -f $TMP ; docker volume rm $PG_VOLUME"

user=$(old 'printf %s "$POSTGRES_USER"')
base=$(old 'printf %s "$POSTGRES_DB"')
password=$(old 'printf %s "$POSTGRES_PASSWORD"')

others=$(old 'psql -qtA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname NOT IN (current_database(), \$\$postgres\$\$)"')
[ -z "$others" ] || echo "Attention : ces autres bases ne sont PAS copiées (elles restent dans l'ancien volume) : $others"

# Un échec ne doit laisser aucun volume à moitié rempli, sur lequel « up » démarrerait.
created=
done_=
cleanup() {
  docker rm -f -v "$TMP" >/dev/null 2>&1 || true
  [ -n "$done_" ] && return
  [ -n "$created" ] && docker volume rm "$PG_VOLUME" >/dev/null 2>&1
  echo "Rien n'a changé dans l'ancienne base. Pour remettre le site : docs/ops/postgres-19.md, « Revenir en arrière »." >&2
}
trap cleanup EXIT
# dash n'exécute pas le piège EXIT sur Ctrl-C ou coupure SSH sans ceci.
trap 'exit 1' INT TERM HUP

echo "1/4 Arrêt des services qui écrivent"
$COMPOSE stop bot web-api web backup >/dev/null || fail "arrêt des services : rien ne doit écrire pendant la copie"

echo "2/4 Copie de l'ancienne base dans $DUMP"
(umask 077; old 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$DUMP") || fail "pg_dump"
before=$(printf '%s' "$COUNTS" | old "$ASK") || fail "comptage de l'ancienne base"

echo "3/4 Base neuve dans le volume $PG_VOLUME"
docker volume create "$PG_VOLUME" >/dev/null
created=1
docker run -d --name "$TMP" -v "$PG_VOLUME:/var/lib/postgresql" \
  -e POSTGRES_USER="$user" -e POSTGRES_DB="$base" -e POSTGRES_PASSWORD="$password" "$PG_IMAGE" >/dev/null
i=0
# Par TCP : pendant son initialisation, le serveur n'écoute que sur son socket.
until docker exec "$TMP" pg_isready -q -h 127.0.0.1 -U "$user" -d "$base"; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || fail "PostgreSQL 19 ne démarre pas : docker logs $TMP"
  sleep 1
done

echo "4/4 Restauration et vérification"
new 'psql -q -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$DUMP" >/dev/null ||
  fail "restauration"
after=$(printf '%s' "$COUNTS" | new "$ASK") || fail "comptage de la nouvelle base"
[ "$before" = "$after" ] || fail "les nombres de lignes diffèrent"
docker stop "$TMP" >/dev/null
done_=1

echo "Terminé : $(printf '%s\n' "$after" | wc -l | tr -d ' ') tables identiques. Garder $DUMP quelques jours."
echo "Suite : docs/ops/postgres-19.md, étape 3 (base, migrations, puis le reste)."
