#!/bin/sh
# Teste le service de sauvegarde (backup/lib/*.sh, backup/run.sh, backup/restore.sh).
# Variables PG* : base PostgreSQL jetable (CI : service « db » ; local : voir le plan).
# Les tests d'offsite se sautent sans rclone ; l'écouteur HTTP factice utilise nc (busybox).
set -eu

LIB=${LIB:-backup/lib}
T=$(mktemp -d)
LISTEN_PID=""
trap 'kill $LISTEN_PID 2>/dev/null || true; rm -rf "$T"' EXIT

step() { echo "• $*"; }
fail() { echo "ÉCHEC : $*" >&2; exit 1; }
count() { ls "$1" 2>/dev/null | grep -c "$2" || true; }

# Écouteur HTTP à usage unique : listen <port> <fichier_requête>
listen() {
  ( printf 'HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n' \
      | nc -l -p "$1" > "$2" ) &
  LISTEN_PID=$!
  ALERT_WEBHOOK_URL="http://127.0.0.1:$1/SECRETTOKEN"; export ALERT_WEBHOOK_URL
  sleep 1
}

# --- Rotation -------------------------------------------------------------------------
. "$LIB/rotate.sh"
d="$T/rot"; mkdir -p "$d"
for n in $(seq -w 1 10); do : > "$d/db-202612$n-0330.sql.gz"; done
for n in 01 02 03; do : > "$d/media-202612$n-0330.tar.gz"; done
rotate_keep "$d" db- 7
[ "$(count "$d" '^db-')" = 7 ] || fail "rotate_keep doit garder 7 db-"
[ -e "$d/db-20261203-0330.sql.gz" ] && fail "le plus ancien db- doit être supprimé"
[ -e "$d/db-20261204-0330.sql.gz" ] || fail "le 7e plus récent db- doit rester"
[ "$(count "$d" '^media-')" = 3 ] || fail "rotate_keep db- ne doit pas toucher media-"
rotate_keep "$d" media- 7
[ "$(count "$d" '^media-')" = 3 ] || fail "moins de n fichiers : rien à supprimer"
rotate_keep "$T/inexistant" db- 7 || fail "dossier absent : code 0 attendu"

: > "$T/orig.txt"; echo contenu > "$T/orig.txt"
promote_copy "$T/orig.txt" "$T/dest/weekly"
cmp -s "$T/orig.txt" "$T/dest/weekly/orig.txt" || fail "promote_copy doit copier à l'identique"
[ -e "$T/orig.txt" ] || fail "promote_copy ne doit pas toucher l'original"

# --- Alerte ---------------------------------------------------------------------------
. "$LIB/alert.sh"
unset ALERT_WEBHOOK_URL
if alert_send "x" >/dev/null 2>&1; then fail "alert_send sans URL doit renvoyer 1"; fi

export ALERT_WEBHOOK_URL="http://127.0.0.1:18080/SECRETTOKEN"
listen 18080 "$T/req.txt"
out=$(alert_send "Sauvegarde Hermes : essai" 2>&1) || fail "alert_send doit réussir : $out"
wait "$LISTEN_PID" 2>/dev/null || true
grep -q 'Sauvegarde Hermes : essai' "$T/req.txt" || fail "le texte doit être dans la requête"
grep -q '"allowed_mentions":{"parse":\[\]}' "$T/req.txt" || fail "aucune mention ne doit être permise"
echo "$out" | grep -q SECRETTOKEN && fail "l'URL ne doit pas apparaître dans la sortie (succès)"

export ALERT_WEBHOOK_URL="http://127.0.0.1:18081/SECRETTOKEN"
if out=$(alert_send "x" 2>&1); then fail "webhook injoignable : code 1 attendu"; fi
echo "$out" | grep -q SECRETTOKEN && fail "l'URL ne doit pas apparaître dans la sortie (échec)"
unset ALERT_WEBHOOK_URL

# --- Dump, médias, test de restauration ---------------------------------------------------
. "$LIB/dump.sh"
. "$LIB/verify.sh"
psql -q -d postgres -c 'DROP DATABASE IF EXISTS backup_test' -c 'CREATE DATABASE backup_test' >/dev/null
export PGDATABASE=backup_test
psql -q -c 'CREATE TABLE a(i int)' -c 'INSERT INTO a SELECT generate_series(1,3)' -c 'CREATE TABLE b(i int)'
export VERIFY_TMP="$T/verify"; mkdir -p "$VERIFY_TMP"; chmod 755 "$T" "$VERIFY_TMP"  # postgres doit pouvoir y descendre
o="$T/dump"; mkdir -p "$o"

dump_db "$o/db-1.sql.gz" || fail "dump_db doit réussir"
gzip -t "$o/db-1.sql.gz" || fail "le dump doit être un gzip valide"
[ "$(count "$o" '\.tmp')" = 0 ] || fail "aucun .tmp ne doit rester après un dump réussi"

rm -f "$o"/*
if ( PGHOST=hote-inexistant; export PGHOST; dump_db "$o/db-2.sql.gz" ) 2>/dev/null; then fail "hôte injoignable : échec attendu"; fi
[ -z "$(ls -A "$o")" ] || fail "échec de dump : aucun fichier ne doit rester ($(ls "$o"))"
if ( PGPASSWORD=faux; export PGPASSWORD; dump_db "$o/db-3.sql.gz" ) 2>/dev/null; then fail "mauvais mot de passe : échec attendu"; fi
[ -z "$(ls -A "$o")" ] || fail "mot de passe faux : aucun fichier ne doit rester ($(ls "$o"))"

MEDIA_DIR="$T/media"; export MEDIA_DIR; mkdir -p "$MEDIA_DIR"
dump_media "$o/media-1.tar.gz" || fail "dump_media sur dossier vide doit réussir"
tar -tzf "$o/media-1.tar.gz" >/dev/null || fail "l'archive d'un dossier vide doit être valide"
: > "$MEDIA_DIR/x.png"
dump_media "$o/media-2.tar.gz" || fail "dump_media doit réussir"
tar -tzf "$o/media-2.tar.gz" | grep -q 'x.png' || fail "x.png doit être dans l'archive"
if MEDIA_DIR="$T/absent" dump_media "$o/media-3.tar.gz" 2>/dev/null; then fail "dossier de médias absent : échec attendu"; fi
[ -e "$o/media-3.tar.gz" ] && fail "pas d'archive au nom final après échec"

dump_db "$o/good.sql.gz"
verify_db_dump "$o/good.sql.gz" || fail "un dump sain doit se restaurer"
[ -z "$(ls -A "$VERIFY_TMP")" ] || fail "le cluster jetable doit être supprimé (succès)"

printf 'ceci n est pas du sql\n' | gzip > "$o/junk.sql.gz"
if verify_db_dump "$o/junk.sql.gz" 2>/dev/null; then fail "un dump invalide doit échouer"; fi
[ -z "$(ls -A "$VERIFY_TMP")" ] || fail "le cluster jetable doit être supprimé (échec)"

psql -q -c 'CREATE TABLE c(i int)'
if verify_db_dump "$o/good.sql.gz" 2>/dev/null; then fail "table ajoutée depuis le dump : échec attendu"; fi
psql -q -c 'DROP TABLE c'

pg_dump --no-owner --no-acl --schema-only | gzip > "$o/schema.sql.gz"
if verify_db_dump "$o/schema.sql.gz" 2>/dev/null; then fail "table vivante non vide restaurée vide : échec attendu"; fi

head -c 100000 /dev/urandom > "$MEDIA_DIR/big.bin"
dump_media "$o/media-big.tar.gz"
verify_media_archive "$o/media-big.tar.gz" || fail "archive saine : succès attendu"
head -c 50000 "$o/media-big.tar.gz" > "$o/media-cut.tar.gz"
if verify_media_archive "$o/media-cut.tar.gz" 2>/dev/null; then fail "archive tronquée : échec attendu"; fi


# --- Copie externe et restauration ----------------------------------------------------------
. "$LIB/offsite.sh"
BACKUP_DIR="$T/bk"; export BACKUP_DIR
unset RCLONE_REMOTE
offsite_sync >/dev/null || fail "RCLONE_REMOTE absent : code 0 attendu (copie externe désactivée)"

if command -v rclone >/dev/null 2>&1; then
  mkdir -p "$BACKUP_DIR/daily"
  for n in 01 02 03; do : > "$BACKUP_DIR/daily/db-202612$n-0330.sql.gz"; done
  : > "$BACKUP_DIR/.last_success"
  RCLONE_REMOTE="$T/remote"; export RCLONE_REMOTE
  offsite_sync >/dev/null 2>&1 || fail "offsite_sync doit réussir"
  [ "$(count "$T/remote/daily" '^db-')" = 3 ] || fail "la remote doit contenir les 3 dumps"
  [ -e "$T/remote/.last_success" ] && fail ".last_success ne doit pas partir sur la remote"
  rotate_keep "$BACKUP_DIR/daily" db- 2
  offsite_sync >/dev/null 2>&1 || fail "second offsite_sync doit réussir"
  [ "$(count "$T/remote/daily" '^db-')" = 2 ] || fail "la remote doit suivre la rotation locale"
  rm -f "$BACKUP_DIR"/daily/db-*
  if offsite_sync >/dev/null 2>&1; then fail "aucun dump local : offsite_sync doit refuser"; fi
  [ "$(count "$T/remote/daily" '^db-')" = 2 ] || fail "la remote doit rester intacte quand le local est vide"
  unset RCLONE_REMOTE
else
  echo "rclone absent : tests d'offsite sautés"
fi

sh backup/restore.sh db "$o/good.sql.gz" restore_test >/dev/null 2>&1 || fail "restore.sh db doit réussir"
[ "$(psql -tAq -d restore_test -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")" = 2 ] || fail "2 tables attendues après restauration"
[ "$(psql -tAq -d restore_test -c 'SELECT count(*) FROM a')" = 3 ] || fail "a doit avoir 3 lignes"
if sh backup/restore.sh db "$o/good.sql.gz" restore_test >/dev/null 2>&1; then fail "base cible existante : refus attendu"; fi
psql -q -d postgres -c 'DROP DATABASE restore_test'

sh backup/restore.sh media "$o/media-2.tar.gz" "$T/restored_media" >/dev/null 2>&1 || fail "restore.sh media doit réussir"
[ -e "$T/restored_media/x.png" ] || fail "x.png doit être restauré"
if sh backup/restore.sh media "$o/media-2.tar.gz" "$T/restored_media" >/dev/null 2>&1; then fail "dossier non vide : refus attendu"; fi


# --- Orchestrateur (run_once, needs_catchup, next_wait) -------------------------------------
export TZ=UTC BACKUP_LIB="$LIB" BACKUP_SOURCE_ONLY=1 BACKUP_TIME=03:30
. backup/run.sh
ep() { date -u -d "$1" +%s; }
unset RCLONE_REMOTE
rm -rf "$MEDIA_DIR"; mkdir -p "$MEDIA_DIR"; echo image > "$MEDIA_DIR/a.png"

# Mercredi, vraie vérification de restauration, aucune alerte attendue
step "Mercredi"
BACKUP_DIR="$T/run1"; export BACKUP_DIR
export ALERT_WEBHOOK_URL="http://127.0.0.1:18082/SECRETTOKEN"
listen 18082 "$T/req-wed.txt"
export BACKUP_NOW_EPOCH=$(ep "2026-12-02 04:00:00")
run_once >/dev/null 2>&1 || fail "run_once (mercredi) doit réussir"
[ "$(count "$BACKUP_DIR/daily" '^db-20261202-0400')" = 1 ] || fail "un dump db- daté attendu dans daily/"
[ "$(count "$BACKUP_DIR/daily" '^media-20261202-0400')" = 1 ] || fail "une archive media- datée attendue dans daily/"
[ -s "$BACKUP_DIR/.last_success" ] || fail ".last_success doit être écrit"
[ "$(stat -c %a "$BACKUP_DIR"/daily/db-*.sql.gz)" = 600 ] || fail "le dump ne doit être lisible que par son propriétaire (600)"
[ "$(stat -c %a "$BACKUP_DIR/daily")" = 700 ] || fail "daily/ ne doit être accessible qu'à son propriétaire (700)"
[ -e "$BACKUP_DIR/weekly" ] || [ -e "$BACKUP_DIR/monthly" ] && fail "ni weekly/ ni monthly/ un mercredi"
kill $LISTEN_PID 2>/dev/null || true
[ ! -s "$T/req-wed.txt" ] || fail "aucune alerte attendue en cas de succès un mercredi"

# Les trois cas suivants testent l'orchestration, pas la restauration (déjà testée plus haut)
verify_db_dump() { return 0; }

# Dimanche : promotion hebdomadaire + message « OK »
step "Dimanche"
BACKUP_DIR="$T/run2"; export BACKUP_DIR
listen 18083 "$T/req-sun.txt"
export BACKUP_NOW_EPOCH=$(ep "2026-12-06 04:00:00")
run_once >/dev/null 2>&1 || fail "run_once (dimanche) doit réussir"
wait "$LISTEN_PID" 2>/dev/null || true
[ "$(count "$BACKUP_DIR/weekly" '^db-')" = 1 ] && [ "$(count "$BACKUP_DIR/weekly" '^media-')" = 1 ] || fail "weekly/ doit contenir db- et media-"
grep -q 'Sauvegardes Hermes OK' "$T/req-sun.txt" || fail "message OK attendu le dimanche"

# 1er du mois (un mardi) : promotion mensuelle, pas d'hebdomadaire
step "1er du mois"
BACKUP_DIR="$T/run3"; export BACKUP_DIR
export BACKUP_NOW_EPOCH=$(ep "2026-12-01 04:00:00")
run_once >/dev/null 2>&1 || fail "run_once (1er du mois) doit réussir"
[ "$(count "$BACKUP_DIR/monthly" '^db-')" = 1 ] && [ "$(count "$BACKUP_DIR/monthly" '^media-')" = 1 ] || fail "monthly/ doit contenir db- et media-"
[ -e "$BACKUP_DIR/weekly" ] && fail "pas de weekly/ un mardi"

# Échec du dump : alerte avec l'étape, retour ≠ 0, .last_success intact
step "Échec du dump"
BACKUP_DIR="$T/run4"; export BACKUP_DIR; mkdir -p "$BACKUP_DIR"; echo 123 > "$BACKUP_DIR/.last_success"
listen 18084 "$T/req-fail.txt"
export BACKUP_NOW_EPOCH=$(ep "2026-12-02 04:00:00")
if ( PGPASSWORD=faux; export PGPASSWORD; run_once >/dev/null 2>&1 ); then fail "run_once doit échouer avec un mauvais mot de passe"; fi
wait "$LISTEN_PID" 2>/dev/null || true
grep -q "échec à l'étape dump-db" "$T/req-fail.txt" || fail "l'alerte doit nommer l'étape dump-db"
[ "$(cat "$BACKUP_DIR/.last_success")" = 123 ] || fail ".last_success doit rester intact après un échec"
unset ALERT_WEBHOOK_URL

# Rotation : 9 jours de suite, 7 quotidiennes gardées
step "Rotation :"
BACKUP_DIR="$T/run5"; export BACKUP_DIR
base=$(ep "2026-12-02 04:00:00"); i=0
while [ "$i" -lt 9 ]; do
  export BACKUP_NOW_EPOCH=$((base + i * 86400))
  run_once >/dev/null 2>&1 || fail "run_once jour $i doit réussir"
  i=$((i + 1))
done
[ "$(count "$BACKUP_DIR/daily" '^db-')" = 7 ] || fail "7 db- attendus après 9 jours"
[ "$(count "$BACKUP_DIR/daily" '^media-')" = 7 ] || fail "7 media- attendus après 9 jours"

# Rattrapage : needs_catchup (0 = une sauvegarde est due)
step "Rattrapage"
needs_catchup "" "$(ep '2026-12-02 04:00:00')" || fail "aucun succès connu : rattrapage attendu"
if needs_catchup "$(ep '2026-12-02 03:30:05')" "$(ep '2026-12-02 04:00:00')"; then fail "déjà sauvegardé aujourd'hui : pas de rattrapage"; fi
if needs_catchup "$(ep '2026-12-01 03:30:05')" "$(ep '2026-12-02 03:00:00')"; then fail "avant l'heure prévue : pas de rattrapage"; fi
needs_catchup "$(ep '2026-12-01 03:30:05')" "$(ep '2026-12-02 04:00:00')" || fail "nuit manquée : rattrapage attendu"

# Attente jusqu'à la prochaine heure prévue
step "Attente jusqu"
export BACKUP_NOW_EPOCH=$(ep "2026-12-02 02:00:00")
[ "$(next_wait)" = 5400 ] || fail "02:00 → 03:30 : 5400 s attendues, obtenu $(next_wait)"
export BACKUP_NOW_EPOCH=$(ep "2026-12-02 04:00:00")
[ "$(next_wait)" = 84600 ] || fail "04:00 → 03:30 demain : 84600 s attendues, obtenu $(next_wait)"
unset BACKUP_NOW_EPOCH

echo "OK"
