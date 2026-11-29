#!/bin/sh
# bot et web-api. Aucun secret : les tests du bot ne touchent jamais Discord.
# Le cache pip vit dans .pip/ à la racine, chemin du cache GitLab du job.
# usage : ci/python.sh lint
#         ci/python.sh test bot|web-api
set -eu
export PIP_CACHE_DIR="$PWD/.pip" PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore

case "${1:-}:${2:-}" in
  lint:)
    pip install -q "flake8==7.5.0"
    # Erreurs bloquantes seulement (syntaxe, noms indéfinis) : le dépôt n'a pas de
    # configuration de style commune, le reste serait du bruit.
    flake8 --count --select=E9,F63,F7,F82 --show-source --statistics bot web-api
    ;;
  test:bot | test:web-api)
    cd "$2"
    pip install -q -r requirements.txt -r requirements-dev.txt
    python -m pytest -q -p no:cacheprovider --junitxml=pytest-junit.xml
    ;;
  *)
    echo "usage : $0 lint | $0 test bot|web-api" >&2
    exit 2
    ;;
esac
