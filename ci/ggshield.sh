#!/bin/sh
# Second avis GitGuardian : dit si un secret détecté est encore VALIDE. Job désactivé
# dans .gitlab/ci/scan.yml ; script gardé pour le réactiver tel quel.
# Sans clé, ou sans verdict du service (clé refusée, panne, quota), sortie 42 :
# avertissement visible (allow_failure: exit_codes: 42), jamais un vert qui n'a rien
# vérifié. gitleaks reste la garde bloquante dans tous les cas.
set -u

if [ -z "${GITGUARDIAN_API_KEY:-}" ]; then
  echo "GITGUARDIAN_API_KEY absente : aucun scan GitGuardian effectué." >&2
  exit 42
fi

# Jamais --show-secrets : la valeur finirait dans un log persistant.
rc=0
ggshield secret scan --no-check-for-updates ci || rc=$?
case "$rc" in
  0) ;;
  1) echo "Secret détecté : le RÉVOQUER, puis purger l'historique." >&2; exit 1 ;;
  2) echo "ggshield a rejeté la ligne de commande (code 2)." >&2; exit 1 ;;
  *) echo "Verdict GitGuardian indisponible (code $rc : clé, service ou quota)." >&2; exit 42 ;;
esac
