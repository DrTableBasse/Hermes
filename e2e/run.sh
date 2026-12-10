#!/bin/sh
# Tests de bout en bout sur une pile jetable. Usage : sh e2e/run.sh [options de playwright test]
# KEEP=1 laisse la pile en route après les tests (http://localhost:3100).
set -eu
cd "$(dirname "$0")/.."

compose() { docker compose -p hermes-e2e -f e2e/compose.e2e.yml "$@"; }

docker info >/dev/null 2>&1 || { echo "Docker ne répond pas : démarre Docker Desktop." >&2; exit 1; }
command -v node >/dev/null 2>&1 || { echo "Node est introuvable." >&2; exit 1; }

# Un seul passage à la fois : le second détruirait la pile du premier en sortant. La création est atomique ;
# le verrou d'un passage tué (processus disparu) est repris.
verrou="${TMPDIR:-/tmp}/hermes-e2e.verrou"
if ! (set -C; echo $$ > "$verrou") 2>/dev/null; then
  if kill -0 "$(cat "$verrou")" 2>/dev/null; then
    echo "Un autre passage est en cours." >&2
    exit 1
  fi
  echo $$ > "$verrou"
fi
trap 'rm -f "$verrou"' EXIT

# Une pile déjà là a été gardée avec KEEP=1 ou vient d'un passage interrompu : on n'y touche pas.
if [ -n "$(compose ps -aq)" ]; then
  echo "La pile hermes-e2e existe déjà (gardée avec KEEP=1, ou passage interrompu)." >&2
  echo "Pour la détruire : docker compose -p hermes-e2e -f e2e/compose.e2e.yml down -v" >&2
  exit 1
fi

cleanup() {
  status=$?
  if [ "${KEEP:-}" = 1 ]; then
    echo "Pile laissée en route. Pour la détruire : docker compose -p hermes-e2e -f e2e/compose.e2e.yml down -v"
  else
    compose down -v --remove-orphans >/dev/null 2>&1 || echo "Pile non détruite : docker compose -p hermes-e2e down -v" >&2
  fi
  rm -f "$verrou"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# npm écrit node_modules/.package-lock.json à chaque installation : plus ancien que le verrou, on réinstalle.
[ e2e/node_modules/.package-lock.json -nt e2e/package-lock.json ] || (cd e2e && npm ci --no-audit --no-fund)
(cd e2e && node --test couverture.test.mjs >/dev/null) || { echo "couverture.test.mjs échoue : cd e2e && node --test" >&2; exit 1; }
(cd e2e && npx playwright install chromium >/dev/null)

# Aucun conteneur ici : il ne peut rester que des volumes d'un ancien passage.
compose down -v --remove-orphans >/dev/null 2>&1 || true
compose up -d db

i=0
until compose exec -T db pg_isready -q -h 127.0.0.1 -U hermes -d hermes; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || { echo "PostgreSQL ne démarre pas." >&2; exit 1; }
  sleep 1
done

# PSQL est imposé : sans lui, db/migrate.sh viserait la pile du dépôt et son .env.
PSQL="docker compose -p hermes-e2e -f e2e/compose.e2e.yml exec -T db psql -q -v ON_ERROR_STOP=1 -U hermes -d hermes"
export PSQL
$PSQL < db/init.sql >/dev/null
MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh >/dev/null
$PSQL < e2e/seed.sql >/dev/null

compose up -d --build --wait --wait-timeout 300

# En sous-shell : le nettoyage doit s'exécuter depuis la racine du dépôt.
(cd e2e && npx playwright test "$@")

# La couverture n'a de sens que sur la suite entière : une route sans cas la fait échouer.
[ "$#" -gt 0 ] || (cd e2e && node couverture.mjs)
