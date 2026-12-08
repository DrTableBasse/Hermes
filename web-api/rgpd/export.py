"""Assemble l'archive ZIP des données d'un membre, en mémoire. Rien n'est écrit ni conservé.

Aucune exception n'est rattrapée : une requête qui échoue fait échouer tout l'export.
"""
import asyncio
import io
import json
import zipfile
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import database
from rgpd.lisezmoi import TEXT
from rgpd.mask import TRANSFORMS, Others
from rgpd.registry import SOURCES

PARIS = ZoneInfo("Europe/Paris")
_MAX_SAFE_INT = 2**53
# Hors du site, la protection « sandbox » ne s'applique plus : la transcription se protège elle-même.
_HTML_HEAD = ('<!DOCTYPE html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
              "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\">")


def archive_name(now: datetime) -> str:
    return f"mes-donnees-{now.astimezone(PARIS):%Y-%m-%d}.zip"


def _plain(value):
    """Valeur JSON : dates en ISO 8601, grands entiers (identifiants Discord) en chaînes."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, (str, float)):
        return value
    if isinstance(value, int):
        return str(value) if abs(value) > _MAX_SAFE_INT else value
    if isinstance(value, Decimal):
        return _plain(int(value)) if value == value.to_integral_value() else float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _decode(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


async def _others(discord_id: int) -> Others:
    mine: set[str] = set()
    names: set[str] = set()
    for row in await database.fetch("SELECT user_id, username, nickname FROM user_voice_data"):
        target = mine if row["user_id"] == discord_id else names
        target.update(n.strip().lower() for n in (row["username"], row["nickname"]) if n)
    return Others(me=discord_id, names=frozenset(names - mine))


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            # Un caractère isolé illisible dans un texte ne doit pas empêcher l'export.
            archive.writestr(name, content.encode("utf-8", "replace"))
    return buffer.getvalue()


async def build_export(discord_id: int, now: datetime) -> bytes:
    others = await _others(discord_id)
    documents: dict[str, dict[str, list]] = {}
    transcripts: dict[str, str] = {}
    for source in SOURCES:
        rows: list[dict] = []
        for row in await database.fetch(source.sql, discord_id):
            row = dict(row)
            for column in source.json_columns:
                row[column] = _decode(row.get(column))
            rows += TRANSFORMS[source.transform](row, others) if source.transform else [row]
        if source.file == "tickets":
            for row in rows:
                html = row.pop("transcript", None)
                if html:
                    path = f"tickets/ticket-{row['id']}.html"
                    transcripts[path] = _HTML_HEAD + html
                    row["transcription"] = path
        documents.setdefault(source.file, {}).setdefault(source.key, []).extend(rows)

    files = {"LISEZ-MOI.txt": TEXT.format(date=f"{now.astimezone(PARIS):%d/%m/%Y}")}
    for name, content in documents.items():
        files[f"{name}.json"] = json.dumps(_plain(content), ensure_ascii=False, indent=2)
    files.update(transcripts)
    return await asyncio.to_thread(_zip, files)
