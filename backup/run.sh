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

# Journal : ${LOG_DIR:-/logs}/backup.log (volume partagé) ; repli sur un fichier temporaire si le dossier
# n'est pas inscriptible, pour qu'une alerte parte quand même.
_pick_log_file() {
  _ld=${LOG_DIR:-/logs}
  if mkdir -p "$_ld" 2>/dev/null && [ -w "$_ld" ]; then echo "$_ld/backup.log"; else mktemp; fi
}

# Ramène le journal à ses 2000 dernières lignes quand il dépasse 1 Mo.
_trim_log() {
  [ "$(wc -c < "$1")" -gt 1048576 ] || return 0
  tail -n 2000 "$1" > "$1.tmp" && mv "$1.tmp" "$1"
}

# Échec d'une étape : alerte (embed, ping) avec le segment du journal de CETTE exécution en pièce jointe.
_step_fail() {
  log "échec à l'étape $1" >&2
  _seg=$(mktemp)
  tail -n +$((_log_before + 1)) "$_log_file" > "$_seg" 2>/dev/null
  alert_embed backup_failed "⚠️ Sauvegarde Hermes : échec à l'étape $1" \
    "Étape en cause : $1. Les dernières lignes du journal de l'exécution sont jointes." "$_seg" >/dev/null 2>&1 || true
  rm -f "$_seg"
}

# run_once : une sauvegarde complète. 0 = tout est bon ; ≠ 0 = une étape a échoué (alerte envoyée).
# Les sorties des étapes (dont l'erreur de pg_dump) vont dans le journal, puis sur la sortie standard.
run_once() {
  _log_file=$(_pick_log_file)
  : >> "$_log_file"
  _log_before=$(wc -l < "$_log_file" | tr -d ' ')
  _run_steps >> "$_log_file" 2>&1
  _rc=$?
  tail -n +$((_log_before + 1)) "$_log_file"
  _trim_log "$_log_file"
  return "$_rc"
}

# Corps de run_once. .last_success n'est écrit qu'après dump + archive + test de restauration réussis.
_run_steps() {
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
    alert_embed backup_ok "✅ Sauvegardes Hermes OK" "Taille totale des sauvegardes : $(du -sh "$_dir" | cut -f1)" >/dev/null 2>&1 || true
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
    alert_embed backup_stale "⚠️ Sauvegarde Hermes : aucune sauvegarde réussie depuis plus de 26 h" \
      "Le conteneur vient de démarrer et la dernière sauvegarde réussie date de plus de 26 h : une nuit a été manquée. Un rattrapage va être lancé." \
      "${LOG_DIR:-/logs}/backup.log" >/dev/null 2>&1 || true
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
