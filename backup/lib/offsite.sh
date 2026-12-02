# Copie hors serveur par rclone. À sourcer (sh POSIX).

# offsite_sync : miroir de $BACKUP_DIR (défaut /backups) vers $RCLONE_REMOTE ; le miroir suit la rotation locale.
# Garde-fou : sans aucun dump local, on refuse, car un « sync » depuis un dossier vide viderait la copie distante.
offsite_sync() {
  [ -n "${RCLONE_REMOTE:-}" ] || { echo "copie externe désactivée (RCLONE_REMOTE vide)"; return 0; }
  _os_dir=${BACKUP_DIR:-/backups}
  ls "$_os_dir"/daily/db-*.sql.gz >/dev/null 2>&1 || {
    echo "copie externe refusée : aucun dump local dans $_os_dir/daily" >&2; return 1; }
  rclone sync "$_os_dir" "$RCLONE_REMOTE" --exclude ".last_success"
}
