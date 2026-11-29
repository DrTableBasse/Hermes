#!/bin/sh
# Front Next.js : installation reproductible (lockfile), puis la tâche demandée.
# Le cache npm vit dans .npm/ à la racine, chemin du cache GitLab du job.
# usage : ci/web.sh lint|test|build
set -eu
task=${1:-}
case "$task" in
  lint | test | build) ;;
  *) echo "usage : $0 lint|test|build" >&2; exit 2 ;;
esac
export NEXT_TELEMETRY_DISABLED=1

cd web
npm ci --cache ../.npm --prefer-offline --no-audit --no-fund
case "$task" in
  lint) npm run lint ;;
  # Vitest dimensionne son pool sur les CPU de l'HÔTE, pas sur la part du job : sur un
  # runner qui mène plusieurs jobs à la fois, les workers jsdom s'affament et les tests
  # dépassent leur délai. Deux workers : plus lent, mais stable.
  test) npx vitest run --maxWorkers=2 \
    --reporter=default --reporter=junit --outputFile.junit=vitest-junit.xml ;;
  # next build vérifie aussi le typage TypeScript.
  build) npm run build ;;
esac
