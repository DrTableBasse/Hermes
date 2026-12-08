#!/bin/sh
# Export RGPD (web-api/rgpd) sur une base réellement reconstruite : toute table et toute
# colonne doit être classée, et chaque requête de l'export doit s'exécuter.
# Connexion par les variables PG* du job (base jetable du service).
set -eu
export PIP_CACHE_DIR="$PWD/.pip" PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore

apt-get update -qq
apt-get install -y -qq --no-install-recommends postgresql-client >/dev/null

i=0
until pg_isready -q; do
  i=$((i + 1))
  [ "$i" -lt 30 ] || { echo "PostgreSQL injoignable." >&2; exit 1; }
  sleep 1
done

psql -q -v ON_ERROR_STOP=1 -f db/init.sql
MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh

cd web-api
pip install -q -r requirements.txt -r requirements-dev.txt
HERMES_TEST_DB=1 PG_HOST=db PG_USER="$PGUSER" PG_PASSWORD="$PGPASSWORD" PG_DB="$PGDATABASE" \
  python -m pytest -q -p no:cacheprovider tests/test_rgpd_schema.py tests/test_rgpd_purge_live.py
