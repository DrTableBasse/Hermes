# Dump de la base et archive des médias. À sourcer (sh POSIX).
# Connexion PostgreSQL par les variables PG* (PGPASSWORD, jamais une URL).
# Écriture dans <fichier>.tmp puis mv : un fichier au nom final est toujours complet.

# dump_db <fichier.sql.gz> : sans propriétaires ni droits, pour se restaurer dans n'importe quel cluster.
dump_db() {
  _out=$1; _tmp="$1.tmp"; _rc="$1.rc"
  ( pg_dump --no-owner --no-acl; echo $? > "$_rc" ) | gzip > "$_tmp"
  if [ "$(cat "$_rc" 2>/dev/null)" = 0 ] && gzip -t "$_tmp" 2>/dev/null; then
    rm -f "$_rc"; mv "$_tmp" "$_out"
  else
    rm -f "$_rc" "$_tmp"; return 1
  fi
}

# dump_media <fichier.tar.gz> : archive de $MEDIA_DIR (défaut /data/media) ; un dossier vide donne une archive valide.
dump_media() {
  _out=$1; _tmp="$1.tmp"
  if tar czf "$_tmp" -C "${MEDIA_DIR:-/data/media}" . && gzip -t "$_tmp" 2>/dev/null; then
    mv "$_tmp" "$_out"
  else
    rm -f "$_tmp"; return 1
  fi
}
