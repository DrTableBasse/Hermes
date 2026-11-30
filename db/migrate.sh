#!/bin/sh
# Applique les migrations de db/migrations/ non encore enregistrées dans schema_migrations.
#
#   db/migrate.sh            applique les migrations en attente, dans l'ordre des noms
#   db/migrate.sh --status   liste chaque migration : appliquée, en attente ou modifiée
#   db/migrate.sh --dry-run  liste ce qui serait appliqué, sans rien jouer
#   db/migrate.sh --baseline NNN  enregistre comme déjà appliquées (sans les jouer) les migrations
#                            jusqu'à NNN : à faire UNE fois sur une base existante, avant la première exécution
#
# Connexion : variable PSQL (commande complète) ; sinon psql avec les variables PG*, sinon, sur le
# serveur sans psql, le conteneur `db` de la stack (docker compose exec).
# Une migration est jouée dans sa propre transaction (psql -1) puis enregistrée avec la somme
# SHA-256 de son fichier : une erreur laisse la base comme avant cette migration et arrête tout.
# Un fichier déjà appliqué puis modifié est signalé et jamais rejoué.
# Garde : sur une base existante (table user_voice_data) sans historique, rien n'est joué sans --baseline,
# car un rejeu intégral est destructeur (005 fait DROP TABLE tickets). La CI, qui rejoue volontairement
# sur le schéma de db/init.sql, définit MIGRATE_ALLOW_REPLAY=1.
# 001 et 002 datent de la v1 (doublons, non rejouables) : ignorées, comme dans ci/db-schema.sh.
set -eu

MODE=apply
BASELINE=""
case "${1:-}" in
  "") ;;
  --status) MODE=status ;;
  --dry-run) MODE=dry ;;
  --baseline)
    MODE=baseline
    BASELINE=${2:-}
    printf '%s' "$BASELINE" | grep -qE '^[0-9]{3}$' || { echo "Usage : db/migrate.sh --baseline NNN (3 chiffres)" >&2; exit 2; }
    ;;
  *) echo "Usage : db/migrate.sh [--status|--dry-run|--baseline NNN]" >&2; exit 2 ;;
esac

DIR=${MIGRATIONS_DIR:-db/migrations}
if [ -z "${PSQL:-}" ]; then
  if command -v psql >/dev/null 2>&1; then
    PSQL="psql -q -v ON_ERROR_STOP=1"
  else
    PSQL="docker compose exec -T db psql -q -v ON_ERROR_STOP=1 -U hermes -d hermes"
  fi
fi

sum_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

$PSQL -c "SET client_min_messages = warning" -c "CREATE TABLE IF NOT EXISTS schema_migrations (
  version    TEXT PRIMARY KEY,
  checksum   TEXT NOT NULL,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"

applied=$($PSQL -tA -F '|' -c "SELECT version, checksum FROM schema_migrations")
pending=0

if [ -z "$applied" ] && { [ "$MODE" = apply ] || [ "$MODE" = dry ]; } && [ "${MIGRATE_ALLOW_REPLAY:-}" != 1 ]; then
  existing=$($PSQL -tA -c "SELECT to_regclass('public.user_voice_data') IS NOT NULL")
  if [ "$existing" = t ]; then
    echo "Base existante sans historique de migrations : rien n'a été joué." >&2
    echo "Lancez d'abord db/migrate.sh --baseline NNN (NNN = dernière migration déjà appliquée)." >&2
    echo "Un rejeu intégral détruirait des données (005 fait DROP TABLE tickets)." >&2
    exit 3
  fi
fi

for f in "$DIR"/*.sql; do
  [ -e "$f" ] || continue
  name=${f##*/}
  case "$name" in 00[12]_*) continue ;; esac
  sum=$(sum_of "$f")
  recorded=$(printf '%s\n' "$applied" | sed -n "s/^$name|//p")
  if [ -n "$recorded" ]; then
    if [ "$recorded" != "$sum" ]; then
      echo "ATTENTION : $name modifiée depuis son application (non rejouée)"
    elif [ "$MODE" = status ]; then
      echo "$name  appliquée"
    fi
    continue
  fi
  if [ "$MODE" = baseline ]; then
    if [ "${name%%_*}" -le "$BASELINE" ] 2>/dev/null; then
      $PSQL -c "INSERT INTO schema_migrations (version, checksum) VALUES ('$name', '$sum') ON CONFLICT DO NOTHING"
      echo "Baseline : $name"
    fi
    continue
  fi
  pending=$((pending + 1))
  case "$MODE" in
    status) echo "$name  en attente" ;;
    dry) echo "À appliquer : $name" ;;
    apply)
      echo "Application : $name"
      $PSQL -1 < "$f"
      $PSQL -c "INSERT INTO schema_migrations (version, checksum) VALUES ('$name', '$sum')"
      ;;
  esac
done

if [ "$MODE" != baseline ] && [ "$pending" -eq 0 ]; then
  echo "Aucune migration en attente"
fi
