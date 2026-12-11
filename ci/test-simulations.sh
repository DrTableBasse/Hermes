#!/bin/sh
# Les simulations contre une vraie base jetable : leurs règles répondent et rien n'est écrit.
# Depuis la racine du dépôt. En CI (PGHOST défini) : base du service. Sinon Docker et l'image hermes-bot-tests.
set -eu

if [ -n "${PGHOST:-}" ]; then
  export PIP_CACHE_DIR="$PWD/.pip" PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends postgresql-client >/dev/null
  i=0
  until pg_isready -q; do
    i=$((i + 1)); [ "$i" -lt 30 ] || { echo "PostgreSQL injoignable." >&2; exit 1; }; sleep 1
  done
  psql -q -v ON_ERROR_STOP=1 -f db/init.sql
  MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh
  cd bot
  pip install -q -r requirements.txt -r requirements-dev.txt
  SIMULATION_DB=1 PG_HOST="$PGHOST" PG_USER="$PGUSER" PG_PASSWORD="$PGPASSWORD" PG_DB="$PGDATABASE" \
    exec python -m pytest -q -p no:cacheprovider tests/test_simulate_db.py
fi

nom="hermes-sim-$$"
fin() { docker rm -f "$nom-db" >/dev/null 2>&1 || true; docker network rm "$nom" >/dev/null 2>&1 || true; }
trap fin EXIT INT TERM
docker network create "$nom" >/dev/null
docker run -d --name "$nom-db" --network "$nom" -e POSTGRES_PASSWORD=essai -e POSTGRES_USER=hermes \
  -e POSTGRES_DB=hermes -v "$PWD":/r:ro postgres:19-alpine >/dev/null
i=0
until docker exec "$nom-db" pg_isready -q -h 127.0.0.1 -U hermes; do
  i=$((i + 1)); [ "$i" -lt 60 ] || { echo "PostgreSQL injoignable." >&2; exit 1; }; sleep 1
done
docker exec -w /r -e PGUSER=hermes -e PGDATABASE=hermes "$nom-db" sh -c \
  'psql -q -v ON_ERROR_STOP=1 -f db/init.sql >/dev/null && MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh >/dev/null'
docker run --rm --network "$nom" -v "$PWD":/r -w /r/bot -e SIMULATION_DB=1 -e PG_HOST="$nom-db" -e PG_DB=hermes \
  -e PG_USER=hermes -e PG_PASSWORD=essai hermes-bot-tests python -m pytest -q -p no:cacheprovider tests/test_simulate_db.py
