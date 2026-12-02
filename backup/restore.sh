#!/bin/sh
# Restauration manuelle. Ne remplace jamais rien d'existant : la procédure complète est dans
# docs/ops/restauration.md.
#   restore.sh db    <dump.sql.gz>    <base_cible>   (connexion par les variables PG*)
#   restore.sh media <archive.tar.gz> <dossier>
set -eu

usage() {
  echo "usage : restore.sh db <dump.sql.gz> <base_cible> | restore.sh media <archive.tar.gz> <dossier>" >&2
  exit 2
}
[ $# -eq 3 ] || usage
kind=$1; src=$2; dest=$3
[ -f "$src" ] || { echo "fichier introuvable : $src" >&2; exit 1; }
gzip -t "$src" || { echo "archive corrompue : $src" >&2; exit 1; }

case "$kind" in
  db)
    createdb "$dest" || { echo "la base $dest existe déjà ou n'a pas pu être créée : rien n'a été modifié" >&2; exit 1; }
    if gzip -dc "$src" | psql -q -d "$dest" -v ON_ERROR_STOP=1 >/dev/null; then
      echo "base $dest restaurée depuis $src"
    else
      dropdb "$dest" || true
      echo "restauration échouée : base partielle $dest supprimée" >&2; exit 1
    fi
    ;;
  media)
    if [ -d "$dest" ] && [ -n "$(ls -A "$dest")" ]; then
      echo "le dossier $dest n'est pas vide : rien n'a été modifié" >&2; exit 1
    fi
    mkdir -p "$dest" && tar xzf "$src" -C "$dest"
    echo "médias restaurés dans $dest"
    ;;
  *) usage ;;
esac
