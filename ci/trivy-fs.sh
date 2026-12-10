#!/bin/sh
# Trivy sur le système de fichiers : un rapport JSON, les rendus qui en dérivent, puis
# le gate, en dernier pour que les rapports existent même en échec.
#   vuln     CVE HIGH/CRITICAL, corrigées ou non ; SBOM CycloneDX (vulnérabilités incluses)
#   secret   toutes sévérités, en complément de gitleaks
#   license  inventaire informatif : seule une erreur de scan fait échouer
# Les requirements.txt sont figés (==) et lus ici ; les dépendances indirectes
# (constraints.txt) ne sont couvertes que par le scan des images.
# usage : ci/trivy-fs.sh vuln|secret|license
set -eu
mode=${1:-}
case "$mode" in
  vuln) severity=HIGH,CRITICAL ;;
  secret | license) severity=UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL ;;
  *) echo "usage : $0 vuln|secret|license" >&2; exit 2 ;;
esac
export TRIVY_NO_PROGRESS=true TRIVY_SKIP_VERSION_CHECK=true TRIVY_DISABLE_TELEMETRY=true
# Trivy ne lit pas ce nom de lui-même : il faut le déclarer.
export TRIVY_IGNOREFILE=.trivyignore.yaml
report=trivy-$mode

trivy fs . --scanners "$mode" --severity "$severity" --ignore-unfixed=false \
  --timeout 15m --exit-code 0 --format json --output "$report.json"

if [ "$mode" = license ]; then
  trivy convert --scanners license --format table "$report.json"
  exit 0
fi
if [ "$mode" = vuln ]; then
  trivy convert --format cyclonedx --output "$report-sbom.cdx.json" "$report.json"
fi
trivy convert --severity "$severity" --format template \
  --template "@/contrib/junit.tpl" --output "$report-junit.xml" "$report.json"
trivy convert --severity "$severity" --scanners "$mode" --exit-code 1 "$report.json"
