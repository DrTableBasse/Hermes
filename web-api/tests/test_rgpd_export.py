"""Export RGPD : assemblage de l'archive (rgpd/export.py), base simulée."""
import io
import json
import zipfile
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from rgpd.export import archive_name, build_export

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
EMPTY = ["LISEZ-MOI.txt", "activite.json", "boutique.json", "compte.json", "contributions.json",
         "journaux.json", "moderation.json", "tickets.json"]
CSP = ('<!DOCTYPE html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
       "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\">")


async def _archive(discord_id=1) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(await build_export(discord_id, NOW)))


def _json(archive, name):
    return json.loads(archive.read(name))


async def test_membre_sans_donnee(fake_db):
    archive = await _archive()
    assert sorted(archive.namelist()) == EMPTY
    assert _json(archive, "boutique.json")["solde"] == []
    assert _json(archive, "journaux.json")["actions_equipe"] == []
    assert "au 08/12/2026" in archive.read("LISEZ-MOI.txt").decode("utf-8")


async def test_transcription_isolee(fake_db):
    fake_db.on("FROM tickets t", [
        {"id": 7, "reponses": '{"Sujet": "é"}', "transcript": "<p>salut</p>"},
        {"id": 8, "reponses": "pas du json", "transcript": None},
    ])
    archive = await _archive()
    assert archive.read("tickets/ticket-7.html").decode("utf-8") == CSP + "<p>salut</p>"
    assert "tickets/ticket-8.html" not in archive.namelist()
    first, second = _json(archive, "tickets.json")["tickets"]
    assert first == {"id": 7, "reponses": {"Sujet": "é"}, "transcription": "tickets/ticket-7.html"}
    assert second == {"id": 8, "reponses": "pas du json"}


async def test_identifiants_en_chaines(fake_db):
    fake_db.on('FROM "wallets"', [{"solde": 2**60, "petit": 12, "decimal": Decimal("1.5"), "le": NOW,
                                   "liste": [-(2**60)], "infini": True}])
    assert _json(await _archive(), "boutique.json")["solde"] == [{
        "solde": str(2**60), "petit": 12, "decimal": 1.5, "le": "2026-12-08T10:00:00+00:00",
        "liste": [str(-(2**60))], "infini": True}]


async def test_journal_filtre_et_pseudos_des_autres(fake_db):
    me, other = 1111111111111111111, 2222222222222222222
    fake_db.on("SELECT user_id, username, nickname", [
        {"user_id": me, "username": "moi", "nickname": None},
        {"user_id": other, "username": "Bob", "nickname": "moi"},
    ])
    fake_db.on("FROM audit_events WHERE actor_id", [
        {"occurred_at": NOW, "kind": "command", "action": "/x", "source": "hermes", "channel_name": None,
         "success": True, "target_id": None, "details": json.dumps({"options": {"a": "bob"}})},
        {"occurred_at": NOW, "kind": "command", "action": "/y", "source": "hermes", "channel_name": None,
         "success": True, "target_id": None, "details": json.dumps({"options": {"a": "moi"}})},
    ])
    first, second = _json(await _archive(me), "journaux.json")["mes_actions"]
    assert "details" not in first
    assert second["details"] == {"options": {"a": "moi"}}


async def test_requete_en_echec(fake_db):
    def boom(*_):
        raise RuntimeError("base en panne")

    fake_db.on("FROM site_requests", boom)
    with pytest.raises(RuntimeError):
        await build_export(1, NOW)


def test_nom_a_la_date_de_paris():
    assert archive_name(datetime(2026, 12, 7, 23, 30, tzinfo=timezone.utc)) == "mes-donnees-2026-12-08.zip"
