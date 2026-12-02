# Rotation et promotion des sauvegardes. À sourcer (sh POSIX).

# rotate_keep <dossier> <préfixe> <n> : garde les n fichiers <préfixe>* les plus récents.
# Les noms portent la date (AAAAMMJJ-HHMM) : le tri par nom est le tri chronologique.
rotate_keep() {
  _dir=$1; _prefix=$2; _keep=$3
  [ -d "$_dir" ] || return 0
  ls -1 "$_dir" | grep "^$_prefix" | sort -r | tail -n +$((_keep + 1)) |
    while IFS= read -r _f; do rm -f -- "$_dir/$_f"; done
  return 0
}

# promote_copy <fichier> <dossier_dest> : copie le fichier, l'original reste en place.
promote_copy() {
  mkdir -p "$2" && cp -- "$1" "$2/"
}
