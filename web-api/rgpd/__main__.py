"""Export RGPD en ligne de commande, dans le conteneur web-api.

    python -m rgpd <identifiant Discord> > export.zip   # archive sur la sortie standard
    python -m rgpd --check                              # colonnes non classées, clés étrangères et lignes sans membre
    python -m rgpd --purge-apercu                       # ce que la purge ferait (jamais d'effacement)
"""
import asyncio
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

import database
from rgpd import purge, purge_rules, registry
from rgpd.export import build_export


_KNOWN = ('SELECT EXISTS (SELECT 1 FROM user_voice_data WHERE user_id = $1) '
          'OR EXISTS (SELECT 1 FROM "user" WHERE "discordId" = $1::bigint::text)')


# Tables et colonnes dont la migration 063 recrée la clé étrangère vers user_voice_data : si des lignes
# pointent vers un identifiant absent, ADD CONSTRAINT échouera en production.
_FK_063 = (("warn", "user_id"), ("user_message_stats", "user_id"), ("articles", "author_id"),
           ("media", "uploaded_by"), ("article_comments", "user_id"))


async def _findings() -> list[str]:
    """Ce que ``--check`` signale (une ligne par problème) : colonnes non classées (export et purge), clés
    étrangères vers ``user_voice_data`` sans CASCADE ni SET NULL, lignes sans membre qui feraient échouer la 063."""
    columns: dict[str, set[str]] = {}
    for row in await database.fetch(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'"):
        columns.setdefault(row["table_name"], set()).add(row["column_name"])
    found = [f"export : {name}" for name in registry.unclassified(columns)]
    found += [f"purge : {name}" for name in purge_rules.unclassified_purge(columns)]
    for row in await database.fetch(
            "SELECT conrelid::regclass::text AS tbl, conname, confdeltype FROM pg_constraint "
            "WHERE contype = 'f' AND confrelid = 'user_voice_data'::regclass AND confdeltype NOT IN ('c', 'n')"):
        found.append(f"clé étrangère sans CASCADE ni SET NULL : {row['tbl']}.{row['conname']}")
    for table, column in _FK_063:
        if columns and table not in columns:
            continue
        if columns and column not in columns[table]:
            found.append(f"{table}.{column} : colonne absente (la migration 063 échouera)")
            continue
        n = await database.fetchval(
            f'SELECT count(*) FROM "{table}" t WHERE t."{column}" IS NOT NULL '
            f'AND NOT EXISTS (SELECT 1 FROM user_voice_data v WHERE v.user_id = t."{column}")')
        if n:
            found.append(f"{table}.{column} : {n} ligne(s) sans membre (la migration 063 échouera)")
    return found


async def _check() -> int:
    findings = await _findings()
    for line in findings:
        print(line)
    return 1 if findings else 0


async def _purge_apercu() -> int:
    """Une ligne par candidat à la purge, puis les orphelins sans date. Toujours en essai, quel que soit
    ``RGPD_PURGE`` : chaque membre est joué dans une transaction annulée."""
    now = datetime.now(timezone.utc)
    todo = await purge.candidates(now)
    answer = await purge._ask_bot(list(dict.fromkeys(c.user_id for c in todo))) if todo else (set(), set())
    if answer is None:
        print("Bot injoignable : présence et bannissement non vérifiés.", file=sys.stderr)
    present, banned = answer or (set(), set())
    for c in todo:
        who = "(orphelin)" if c.orphan else (c.username or "-")
        head = f"{c.user_id} | {who} | départ {c.left_at:%Y-%m-%d} | étape {c.stage}"
        if c.user_id in present:
            print(f"{head} | sauté : présent sur Discord (épargné)")
        elif c.stage == 2 and c.user_id in banned:
            print(f"{head} | sauté : banni")
        else:
            try:
                async with database.get_conn() as conn:
                    counts = await purge.purge_member(conn, c, apply=False)
                print(f"{head} | {sum(n for t, n in counts.items() if t != purge.handlers.HOMONYMES)} ligne(s)")
            except purge.Skip as skip:
                print(f"{head} | sauté : {skip.reason}")
            except Exception as error:
                print(f"{head} | erreur : {type(error).__name__}")
    undated = await purge.undated_orphans()
    print(f"Orphelins sans date (jamais purgés) : {len(undated)}")
    for uid in undated:
        print(uid)
    return 0


async def _run(argument: str) -> int:
    await database.init_pool()
    try:
        if argument == "--check":
            return await _check()
        if argument == "--purge-apercu":
            return await _purge_apercu()
        if not await database.fetchval(_KNOWN, int(argument)):
            print("Identifiant inconnu : aucun membre ni compte, rien n'a été produit.", file=sys.stderr)
            return 1
        sys.stdout.buffer.write(await build_export(int(argument), datetime.now(timezone.utc)))
        return 0
    finally:
        await database.close_pool()


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not (argv[0] in ("--check", "--purge-apercu") or argv[0].isdigit()):
        print("usage : python -m rgpd <identifiant Discord> | --check | --purge-apercu", file=sys.stderr)
        return 2
    load_dotenv()
    return asyncio.run(_run(argv[0]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
