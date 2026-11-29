#!/bin/sh
# Secrets : l'arbre de travail, puis l'historique git COMPLET. Un secret retiré par
# un commit reste extractible des objets git : la seule correction est de le
# révoquer, puis de réécrire l'historique (git filter-repo --sensitive-data-removal).
# Règles par défaut + .gitleaks.toml ; exceptions triées dans .gitleaksignore.
set -eu

# Sur un clone superficiel, la passe historique sortirait verte sans avoir tout vu.
# Échec fermé : toute autre réponse que « false », erreur de git comprise, bloque.
shallow=$(git rev-parse --is-shallow-repository)
if [ "$shallow" != "false" ]; then
  echo "Clone superficiel : poser GIT_DEPTH: 0 sur le job." >&2
  exit 1
fi

rc=0
echo "=== 1/2 arbre de travail ==="
gitleaks dir . --config .gitleaks.toml --redact -v \
  --report-format junit --report-path gitleaks-worktree-junit.xml || rc=1
echo "=== 2/2 historique git complet ==="
gitleaks git . --config .gitleaks.toml --redact -v \
  --report-format junit --report-path gitleaks-history-junit.xml || rc=1

if [ "$rc" -ne 0 ]; then
  echo "Secret détecté (valeur masquée). Le RÉVOQUER d'abord, puis purger l'historique." >&2
  exit 1
fi
