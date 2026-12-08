#!/bin/sh
# db/init.sql crée une base neuve ; chaque migration doit se REJOUER sans erreur sur
# ce schéma (init.sql porte déjà tout) : une migration non idempotente, ou oubliée
# dans init.sql, casse ici et non en production. 001 et 002 datent de la v1 et ne
# sont pas rejouables : exclues, comme leur double numérotation. C'est db/migrate.sh,
# l'exécuteur utilisé en production, qui rejoue ici.
# Connexion par les variables PG* du job (base jetable du service).
set -eu

names=""
for f in db/migrations/*; do
  n=${f##*/}
  printf '%s\n' "$n" | grep -qxE '[0-9]{3}_[a-z0-9_]+\.sql' \
    || { echo "Nom de migration invalide (NNN_nom.sql) : $n" >&2; exit 1; }
  names="$names$n
"
done
dup=$(printf '%s' "$names" | cut -c1-3 | sort | uniq -d | grep -vxE '00[12]' || true)
[ -z "$dup" ] || { echo "Numéro de migration en double : $dup" >&2; exit 1; }

i=0
until pg_isready -q; do
  i=$((i + 1))
  [ "$i" -lt 30 ] || { echo "PostgreSQL injoignable." >&2; exit 1; }
  sleep 1
done

psql -q -v ON_ERROR_STOP=1 -f db/init.sql
# L'exécuteur de production rejoue tout (001 et 002 ignorées par lui), puis ne doit plus rien appliquer.
MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh
sh db/migrate.sh | grep -q 'Aucune migration en attente'   || { echo "migrate.sh : une seconde exécution doit être sans effet." >&2; exit 1; }
psql -q -v ON_ERROR_STOP=1 -f ci/test-wafi.sql
psql -q -v ON_ERROR_STOP=1 -f ci/test-voice-rooms.sql
psql -q -v ON_ERROR_STOP=1 -f ci/test-birthdays.sql
psql -q -v ON_ERROR_STOP=1 -f ci/test-community-events.sql
psql -q -v ON_ERROR_STOP=1 -f ci/test-rgpd-purge.sql
sh ci/test-migrate.sh
