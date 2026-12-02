#!/bin/sh
# Sauvegarde nocturne de Hermes : base PostgreSQL + médias.
# Cycle : dump → archive des médias → test de restauration → promotion → rotation → copie externe.
# Variables : PG* (connexion), MEDIA_DIR, BACKUP_DIR, BACKUP_TIME, KEEP_DAILY/WEEKLY/MONTHLY,
# ALERT_WEBHOOK_URL, RCLONE_REMOTE. BACKUP_ONCE=1 : une seule sauvegarde puis sortie.
# BACKUP_NOW_EPOCH et BACKUP_SOURCE_ONLY n'existent que pour les tests.
set -u
# Les dumps contiennent des données de membres et des sessions : lisibles par leur seul propriétaire.
umask 077

_lib=${BACKUP_LIB:-$(cd "$(dirname "$0")" && pwd)/lib}
for _f in alert rotate dump verify offsite; do . "$_lib/$_f.sh"; done

# clock_fmt <format> [epoch] : date formatée ; l'heure vient de BACKUP_NOW_EPOCH quand il est défini (tests).
clock_fmt() { date -d "@${2:-${BACKUP_NOW_EPOCH:-$(date +%s)}}" "+$1"; }
log() { echo "$(clock_fmt '%Y-%m-%d %H:%M:%S') $*"; }

_step_fail() {
  log "échec à l'étape $1" >&2
  alert_send "⚠️ Sauvegarde Hermes : échec à l'étape $1" >/dev/null 2>&1 || true
}

# run_once : une sauvegarde complète. 0 = tout est bon ; ≠ 0 = une étape a échoué (alerte envoyée).
# .last_success n'est écrit qu'après dump + archive + test de restauration réussis.
run_once() {
  _dir=${BACKUP_DIR:-/backups}
  _stamp=$(clock_fmt %Y%m%d-%H%M)
  _db="$_dir/daily/db-$_stamp.sql.gz"
  _media="$_dir/daily/media-$_stamp.tar.gz"
  mkdir -p "$_dir/daily"

  log "dump de la base"
  dump_db "$_db" || { _step_fail dump-db; return 1; }
  log "archive des médias"
  dump_media "$_media" || { _step_fail dump-media; return 1; }
  log "test de restauration"
  { verify_db_dump "$_db" && verify_media_archive "$_media"; } || { _step_fail verify; return 1; }
  clock_fmt %s > "$_dir/.last_success"

  [ "$(clock_fmt %u)" = 7 ] && { promote_copy "$_db" "$_dir/weekly"; promote_copy "$_media" "$_dir/weekly"; }
  [ "$(clock_fmt %d)" = 01 ] && { promote_copy "$_db" "$_dir/monthly"; promote_copy "$_media" "$_dir/monthly"; }
  for _k in "daily ${KEEP_DAILY:-7}" "weekly ${KEEP_WEEKLY:-4}" "monthly ${KEEP_MONTHLY:-6}"; do
    set -- $_k
    rotate_keep "$_dir/$1" db- "$2"; rotate_keep "$_dir/$1" media- "$2"
  done

  _ok=0
  log "copie externe"
  offsite_sync || { _step_fail offsite; _ok=1; }
  if [ "$_ok" = 0 ] && [ "$(clock_fmt %u)" = 7 ]; then
    alert_send "✅ Sauvegardes Hermes OK ($(du -sh "$_dir" | cut -f1))" >/dev/null 2>&1 || true
  fi
  log "sauvegarde terminée"
  return "$_ok"
}

# needs_catchup <epoch_dernier_succès|""> <epoch_maintenant> : 0 si une sauvegarde est due
# (aucun succès connu, ou l'heure prévue d'aujourd'hui est passée sans succès depuis).
needs_catchup() {
  [ -n "$1" ] || return 0
  _at=$(date -d "$(clock_fmt %Y-%m-%d "$2") ${BACKUP_TIME:-03:30}:00" +%s)
  [ "$2" -ge "$_at" ] && [ "$1" -lt "$_at" ]
}

# next_wait : secondes jusqu'à la prochaine heure prévue.
next_wait() {
  _now=$(clock_fmt %s)
  _at=$(date -d "$(clock_fmt %Y-%m-%d "$_now") ${BACKUP_TIME:-03:30}:00" +%s)
  [ "$_now" -lt "$_at" ] || _at=$((_at + 86400))
  echo $((_at - _now))
}

main() {
  if [ "${BACKUP_ONCE:-}" = 1 ]; then run_once; exit $?; fi
  _dir=${BACKUP_DIR:-/backups}
  _last=$(cat "$_dir/.last_success" 2>/dev/null || true)
  if [ -n "$_last" ] && [ $(($(clock_fmt %s) - _last)) -gt 93600 ]; then
    alert_send "⚠️ Sauvegarde Hermes : aucune sauvegarde réussie depuis plus de 26 h" >/dev/null 2>&1 || true
  fi
  needs_catchup "$_last" "$(clock_fmt %s)" && { run_once || true; }
  while true; do
    sleep "$(next_wait)"
    _last=$(cat "$_dir/.last_success" 2>/dev/null || true)
    # Réveil trop tôt (changement d'heure) : on ne sauvegarde pas deux fois.
    needs_catchup "$_last" "$(clock_fmt %s)" && { run_once || true; }
  done
}

[ "${BACKUP_SOURCE_ONLY:-}" = 1 ] || main "$@"
