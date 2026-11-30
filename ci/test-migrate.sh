#!/bin/sh
# Teste db/migrate.sh sur des migrations de fixture (base jetable `migtest`).
# PSQL_BASE : commande psql sans base (CI : « psql » avec les variables PG* ; local : « docker exec -i <pg> psql -U postgres »).
set -eu

PSQL_BASE=${PSQL_BASE:-psql}
$PSQL_BASE -q -d postgres -c 'DROP DATABASE IF EXISTS migtest' -c 'CREATE DATABASE migtest' >/dev/null
export PSQL="$PSQL_BASE -q -v ON_ERROR_STOP=1 -d migtest"
dir=$(mktemp -d)
export MIGRATIONS_DIR="$dir"
trap 'rm -rf "$dir"' EXIT

fail() { echo "ÉCHEC : $*" >&2; exit 1; }
has_table() { [ "$($PSQL -tA -c "SELECT to_regclass('public.$1') IS NOT NULL")" = "t" ]; }

printf 'CREATE TABLE IF NOT EXISTS t1 (id INT);\n' > "$dir/003_a.sql"
printf 'CREATE TABLE IF NOT EXISTS t2 (id INT);\n' > "$dir/004_b.sql"
printf 'CREATE TABLE IF NOT EXISTS t3 (id INT);\nSELECT 1/0;\n' > "$dir/005_bad.sql"
printf 'CREATE TABLE IF NOT EXISTS vieux (id INT);\n' > "$dir/001_v1.sql"

# --status : tout en attente, 001 ignorée comme dans la CI
out=$(sh db/migrate.sh --status)
echo "$out" | grep -q '003_a.sql.*en attente' || fail "--status doit lister 003 en attente : $out"
echo "$out" | grep -q '001_v1.sql' && fail "001 doit être ignorée"

# --dry-run : rien n'est joué
sh db/migrate.sh --dry-run >/dev/null
has_table t1 && fail "--dry-run ne doit rien jouer"

# Échec au milieu : 003 et 004 enregistrées, 005 annulée (t3 absente)
if sh db/migrate.sh >/dev/null 2>&1; then fail "005 doit faire échouer l'exécution"; fi
has_table t1 || fail "003 doit être appliquée"
has_table t2 || fail "004 doit être appliquée"
has_table t3 && fail "005 doit être annulée entièrement"
sh db/migrate.sh --status | grep -q '005_bad.sql.*en attente' || fail "005 doit rester en attente"

# Réparée : seule 005 est jouée
printf 'CREATE TABLE IF NOT EXISTS t3 (id INT);\n' > "$dir/005_bad.sql"
out=$(sh db/migrate.sh)
echo "$out" | grep -q '005_bad.sql' || fail "005 doit être jouée : $out"
echo "$out" | grep -q '003_a.sql' && fail "003 ne doit pas être rejouée"
has_table t3 || fail "005 réparée doit créer t3"

# Rien à faire
sh db/migrate.sh | grep -q 'Aucune migration en attente' || fail "attendu : Aucune migration en attente"

# Somme modifiée : avertissement, pas de rejeu, sortie 0
printf 'CREATE TABLE IF NOT EXISTS t1 (id INT);\nCREATE TABLE IF NOT EXISTS t9 (id INT);\n' > "$dir/003_a.sql"
out=$(sh db/migrate.sh)
echo "$out" | grep -qi 'modifiée' || fail "avertissement de somme attendu : $out"
has_table t9 && fail "un fichier modifié ne doit pas être rejoué"

# ── Base existante sans historique (production) : refus par défaut, --baseline explicite ──
# Un rejeu intégral serait destructeur : certaines migrations font DROP TABLE ou DELETE (005, 007).
$PSQL_BASE -q -d postgres -c 'DROP DATABASE IF EXISTS migtest' -c 'CREATE DATABASE migtest' >/dev/null
$PSQL -c 'CREATE TABLE user_voice_data (user_id BIGINT)' >/dev/null     # signe d'une base de production
rm -f "$dir"/*.sql
printf 'CREATE TABLE IF NOT EXISTS t1 (id INT);
' > "$dir/003_a.sql"
printf 'DROP TABLE IF EXISTS user_voice_data;
' > "$dir/004_danger.sql"
if out=$(sh db/migrate.sh 2>&1); then fail "refus attendu sur une base existante sans historique : $out"; fi
echo "$out" | grep -q -- '--baseline' || fail "le refus doit indiquer --baseline : $out"
has_table user_voice_data || fail "rien ne doit avoir été joué avant le refus"

sh db/migrate.sh --baseline 004 >/dev/null
has_table user_voice_data || fail "--baseline ne joue aucune migration (données détruites)"
has_table t1 && fail "--baseline ne joue aucune migration (t1 créée)"
sh db/migrate.sh --status | grep -q '004_danger.sql  appliquée' || fail "--baseline doit enregistrer 004"

printf 'CREATE TABLE IF NOT EXISTS t5 (id INT);
' > "$dir/005_new.sql"
out=$(sh db/migrate.sh)
echo "$out" | grep -q '005_new.sql' || fail "005 doit être jouée après la baseline : $out"
echo "$out" | grep -q '004_danger.sql' && fail "004 ne doit jamais être jouée"
has_table t5 || fail "005 doit créer t5"
has_table user_voice_data || fail "les données doivent être intactes"

# La CI, elle, rejoue tout volontairement sur le schéma de init.sql.
$PSQL_BASE -q -d postgres -c 'DROP DATABASE IF EXISTS migtest' -c 'CREATE DATABASE migtest' >/dev/null
$PSQL -c 'CREATE TABLE user_voice_data (user_id BIGINT)' >/dev/null
rm -f "$dir"/*.sql
printf 'CREATE TABLE IF NOT EXISTS t1 (id INT);
' > "$dir/003_a.sql"
MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh >/dev/null || fail "MIGRATE_ALLOW_REPLAY=1 doit autoriser le rejeu"
has_table t1 || fail "le rejeu autorisé doit jouer 003"

$PSQL_BASE -q -d postgres -c 'DROP DATABASE IF EXISTS migtest' >/dev/null
echo "OK : migrate.sh"
