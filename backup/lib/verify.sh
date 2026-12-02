# Test de restauration : une sauvegarde jamais restaurée n'est pas une garantie. À sourcer (sh POSIX).

# Exécute une commande PostgreSQL en tant que « postgres » quand on est root (initdb l'exige).
_pg_as() {
  if [ "$(id -u)" = 0 ] && command -v su-exec >/dev/null 2>&1; then su-exec postgres "$@"; else "$@"; fi
}

_tables() { psql -tAq "$@" -c "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY 1"; }

# Corps du test, sans nettoyage : le nettoyage est fait par verify_db_dump dans tous les cas.
_verify_run() {
  _dump=$1; _base=$2; _data="$2/data"; _port=55432
  gzip -t "$_dump" || return 1
  _pg_as initdb -D "$_data" -A trust -U postgres >/dev/null 2>"$_base/initdb.err" || { cat "$_base/initdb.err" >&2; return 1; }
  _pg_as pg_ctl -D "$_data" -o "-p $_port -c listen_addresses='' -k $_base" -w -l "$_base/pg.log" start >/dev/null || return 1
  _r="-h $_base -p $_port -U postgres"
  # shellcheck disable=SC2086
  createdb $_r restored || return 1
  # shellcheck disable=SC2086
  gzip -dc "$_dump" | psql -q $_r -d restored -v ON_ERROR_STOP=1 >/dev/null || return 1
  _live=$(_tables) || return 1
  # shellcheck disable=SC2086
  _back=$(_tables $_r -d restored) || return 1
  [ "$_live" = "$_back" ] || { echo "tables différentes entre la base et la restauration" >&2; return 1; }
  for _t in $_live; do
    _n=$(psql -tAq -c "SELECT count(*) FROM \"$_t\"") || return 1
    # shellcheck disable=SC2086
    _m=$(psql -tAq $_r -d restored -c "SELECT count(*) FROM \"$_t\"") || return 1
    if [ "$_n" -gt 0 ] && [ "$_m" -eq 0 ]; then
      echo "table $_t vide après restauration ($_n lignes dans la base)" >&2; return 1
    fi
  done
}

# verify_db_dump <fichier.sql.gz> : 0 si le dump se recharge dans un cluster jetable et correspond à la base vivante.
verify_db_dump() {
  _b=$(mktemp -d "${VERIFY_TMP:-/tmp}/verify.XXXXXX") || return 1
  if [ "$(id -u)" = 0 ] && command -v su-exec >/dev/null 2>&1; then chown postgres "$_b"; fi
  _verify_run "$1" "$_b"; _status=$?
  _pg_as pg_ctl -D "$_b/data" -m immediate stop >/dev/null 2>&1 || true
  rm -rf "$_b"
  return "$_status"
}

# verify_media_archive <fichier.tar.gz> : l'archive se lit jusqu'au bout.
verify_media_archive() {
  gzip -t "$1" && tar -tzf "$1" >/dev/null
}
