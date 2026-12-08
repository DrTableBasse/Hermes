"""Export RGPD en ligne de commande, dans le conteneur web-api.

    python -m rgpd <identifiant Discord> > export.zip   # archive sur la sortie standard
    python -m rgpd --check                              # colonnes non classées de la base courante
"""
import asyncio
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

import database
from rgpd import registry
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


async def _run(argument: str) -> int:
    await database.init_pool()
    try:
        if argument == "--check":
            return await _check()
        if not await database.fetchval(_KNOWN, int(argument)):
            print("Identifiant inconnu : aucun membre ni compte, rien n'a été produit.", file=sys.stderr)
            return 1
        sys.stdout.buffer.write(await build_export(int(argument), datetime.now(timezone.utc)))
        return 0
    finally:
        await database.close_pool()


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not (argv[0] == "--check" or argv[0].isdigit()):
        print("usage : python -m rgpd <identifiant Discord> | --check", file=sys.stderr)
        return 2
    load_dotenv()
    return asyncio.run(_run(argv[0]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
