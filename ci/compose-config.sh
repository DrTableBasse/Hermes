#!/bin/sh
# compose.yml valide avec .env.example, et .env.example couvre toutes les variables
# interpolées : une variable manquante passerait sinon en chaîne vide, sans erreur.
set -eu
cp .env.example .env
docker compose config -q 2> compose.log || { cat compose.log; exit 1; }
cat compose.log
if grep -q "is not set" compose.log; then
  echo "Variable absente de .env.example (voir ci-dessus)." >&2
  exit 1
fi
