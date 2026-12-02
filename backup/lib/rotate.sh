# Rotation et promotion des sauvegardes. À sourcer (sh POSIX).

# rotate_keep <dossier> <préfixe> <n> : garde les n fichiers <préfixe>* les plus récents.
# Les noms portent la date (AAAAMMJJ-HHMM) : le tri par nom est le tri chronologique.
rotate_keep() {
  _rk_dir=$1; _rk_prefix=$2; _rk_keep=$3
  [ -d "$_rk_dir" ] || return 0
  ls -1 "$_rk_dir" | grep "^$_rk_prefix" | sort -r | tail -n +$((_rk_keep + 1)) |
    while IFS= read -r _rk_f; do rm -f -- "$_rk_dir/$_rk_f"; done
  return 0
}

# promote_copy <fichier> <dossier_dest> : copie le fichier, l'original reste en place.
promote_copy() {
  mkdir -p "$2" && cp -- "$1" "$2/"
}
