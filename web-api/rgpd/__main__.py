"""Export RGPD en ligne de commande, dans le conteneur web-api.

    python -m rgpd <identifiant Discord> > export.zip   # archive sur la sortie standard
    python -m rgpd --check                              # colonnes non classées de la base courante
    python -m rgpd --purge-apercu                       # ce que la purge ferait (jamais d'effacement)
"""
import asyncio
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

import database
from rgpd import purge, registry
from rgpd.export import build_export


_KNOWN = ('SELECT EXISTS (SELECT 1 FROM user_voice_data WHERE user_id = $1) '
          'OR EXISTS (SELECT 1 FROM "user" WHERE "discordId" = $1::bigint::text)')


async def _check() -> int:
    columns: dict[str, set[str]] = {}
    for row in await database.fetch(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'"):
        columns.setdefault(row["table_name"], set()).add(row["column_name"])
    missing = registry.unclassified(columns)
    for name in missing:
        print(name)
    return 1 if missing else 0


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
