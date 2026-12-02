#!/bin/sh
# Teste le service de sauvegarde (backup/lib/*.sh, backup/run.sh, backup/restore.sh).
# Variables PG* : base PostgreSQL jetable (CI : service « db » ; local : voir le plan).
# Les tests d'offsite se sautent sans rclone ; l'écouteur HTTP factice utilise nc (busybox).
set -eu

LIB=${LIB:-backup/lib}
T=$(mktemp -d)
LISTEN_PID=""
trap 'kill $LISTEN_PID 2>/dev/null || true; rm -rf "$T"' EXIT

fail() { echo "ÉCHEC : $*" >&2; exit 1; }
count() { ls "$1" 2>/dev/null | grep -c "$2" || true; }

# Écouteur HTTP à usage unique : listen <port> <fichier_requête>
listen() {
  ( printf 'HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n' \
      | nc -l -p "$1" > "$2" ) &
  LISTEN_PID=$!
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

echo "OK"
