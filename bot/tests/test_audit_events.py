"""Module de journal : helpers purs, et SQL/arguments capturés via un faux db_manager."""
import asyncio
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import audit_events  # noqa: E402
from utils.audit_events import (  # noqa: E402
    MAX_VALUE_LEN, command_options, map_audit_action, timeout_change,
)


class FakeDb:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result
        self.error = error

    async def fetchval(self, query, *args):
        self.calls.append((query, args))
        if self.error:
            raise self.error
        return self.result


class FakeAttachment(discord.Attachment):
    def __init__(self, filename):
        self.filename = filename


def test_command_options_truncates_and_masks():
    long = "x" * (MAX_VALUE_LEN + 100)
    out = command_options("blague", {"texte": long})["texte"]
    assert len(out) == MAX_VALUE_LEN + 1 and out.endswith("…")
    assert command_options("confess", {"message": "secret"}) == {"message": "[masqué]"}


def test_command_options_attachment_by_filename_and_scalars():
    out = command_options("x", {"f": FakeAttachment("photo.png"), "n": 7, "o": True})
    assert out == {"f": "photo.png", "n": "7", "o": "True"}


def test_command_options_role_shown_with_name_and_id():
    role = discord.Role.__new__(discord.Role)
    role.name, role.id = "Modo", 42
    role._state = None
    assert command_options("x", {"r": role}) == {"r": "Modo (42)"}


def test_map_audit_action():
    assert map_audit_action(discord.AuditLogAction.kick) == ("sanction", "kick")
    assert map_audit_action(discord.AuditLogAction.ban) == ("sanction", "ban")
    assert map_audit_action(discord.AuditLogAction.unban) == ("sanction", "unban")
    assert map_audit_action(discord.AuditLogAction.message_delete) == (
        "sanction", "message_delete")
    assert map_audit_action(discord.AuditLogAction.message_bulk_delete) == (
        "sanction", "message_bulk_delete")
    assert map_audit_action(discord.AuditLogAction.channel_create) is None


def test_timeout_change():
    fut = datetime.now(timezone.utc) + timedelta(minutes=10)
    assert timeout_change(N(timed_out_until=None), N(timed_out_until=fut)) == "timeout"
    assert timeout_change(N(timed_out_until=fut), N(timed_out_until=None)) == "untimeout"
    assert timeout_change(N(timed_out_until=None), N(timed_out_until=None)) is None


def test_timeout_change_ignores_past_dates():
    past = datetime.now(timezone.utc) - timedelta(minutes=10)
    # None -> date passée : pas de sanction
    assert timeout_change(N(timed_out_until=None), N(timed_out_until=past)) is None


def test_timeout_change_expired_timeout_cleared_is_not_untimeout():
    past = datetime.now(timezone.utc) - timedelta(minutes=10)
    # date déjà expirée -> None : aucune levée de sanction
    assert timeout_change(N(timed_out_until=past), N(timed_out_until=None)) is None


def test_record_never_raises(monkeypatch, caplog):
    monkeypatch.setattr(audit_events, "db_manager", FakeDb(error=RuntimeError("panne")))
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(audit_events.record(
            kind="command", action="/ping", source="hermes", actor_id=1, actor_name="a"))
    assert result is None
    assert any("Écriture du journal impossible" in r.getMessage() for r in caplog.records)


def test_record_inserts_row_and_returns_id(monkeypatch):
    db = FakeDb(result=17)
    monkeypatch.setattr(audit_events, "db_manager", db)
    result = asyncio.run(audit_events.record(
        kind="sanction", action="kick", source="hermes", actor_id=1, actor_name="a",
        target_id=2, details={"raison": "é"}))
    assert result == 17
    query, args = db.calls[0]
    assert "INSERT INTO audit_events" in query and "RETURNING id" in query
    assert args[:5] == ("sanction", "kick", "hermes", 1, "a")
    assert args[5] == 2 and args[9] is True
    assert args[10] == '{"raison": "é"}'


def test_attach_discord_entry_targets_recent_site_or_hermes_row(monkeypatch):
    db = FakeDb(result=5)
    monkeypatch.setattr(audit_events, "db_manager", db)
    ok = asyncio.run(audit_events.attach_discord_entry(
        action="kick", target_id=2, audit_id=999))
    assert ok is True
    query, args = db.calls[0]
    assert "source IN ('site','hermes')" in query
    assert "NOT details ? 'discord_audit_id'" in query
    assert "make_interval(secs => $4)" in query
    assert args == (999, "kick", 2, 120)


def test_attach_discord_entry_false_without_match(monkeypatch):
    monkeypatch.setattr(audit_events, "db_manager", FakeDb(result=None))
    assert asyncio.run(audit_events.attach_discord_entry(
        action="ban", target_id=3, audit_id=1)) is False


def test_purge_uses_365_days(monkeypatch):
    db = FakeDb(result=12)
    monkeypatch.setattr(audit_events, "db_manager", db)
    assert asyncio.run(audit_events.purge_older_than()) == 12
    query, args = db.calls[0]
    assert "DELETE FROM audit_events" in query
    assert "make_interval(days => $1)" in query
    assert args == (365,)


def test_attach_deleted_by_completes_every_row_of_author_in_channel(monkeypatch):
    """Discord regroupe les suppressions d'un modérateur : toutes les lignes du même
    auteur et du même salon sont complétées, pas seulement la dernière."""
    db = FakeDb(result=3)
    monkeypatch.setattr(audit_events, "db_manager", db)
    ok = asyncio.run(audit_events.attach_deleted_by(
        author_id=5, author_name="Bob", channel_id=300, moderator_id=7, moderator_name="Modo"))
    assert ok is True
    query, args = db.calls[0]
    matched = query.split("matched AS (")[1].split("), fallback")[0]
    assert "actor_id = $3" in matched and "LIMIT" not in matched
    assert "NOT details ? 'deleted_by'" in matched
    assert "count(*)" in query
    assert args == (7, "Modo", 5, "Bob", 300, 10)


def test_attach_deleted_by_false_when_no_row(monkeypatch):
    monkeypatch.setattr(audit_events, "db_manager", FakeDb(result=0))
    assert asyncio.run(audit_events.attach_deleted_by(
        author_id=5, author_name="Bob", channel_id=300, moderator_id=7, moderator_name="Modo")) is False


# ── Boutons, menus, formulaires ──────────────────────────────────────────────

from types import SimpleNamespace as NS  # noqa: E402


def _inter(kind, data, *, message=None, modal=None, bot=False, guild=True):
    store = NS(_modals={data.get("custom_id"): modal} if modal else {})
    return NS(
        type=kind, data=data, message=message,
        user=NS(id=42, display_name="Modo", bot=bot),
        guild=NS(id=1) if guild else None, channel=NS(id=300, name="tickets"),
        client=NS(_connection=NS(_view_store=store)),
    )


def _message(*children):
    return NS(id=900, components=[NS(children=list(children))])


def test_button_label_read_from_message():
    msg = _message(NS(custom_id="autre", label="Non"), NS(custom_id="automod:lift:5", label="Lever le mute"))
    inter = _inter(discord.InteractionType.component,
                   {"custom_id": "automod:lift:5", "component_type": 2}, message=msg)
    action, details = audit_events.describe_interaction(inter)
    assert action == "bouton"
    assert details == {"custom_id": "automod:lift:5", "libellé": "Lever le mute", "message_id": 900}


def test_select_values_resolved_to_names():
    msg = _message(NS(custom_id="pick", label=None, placeholder="Choisir un rôle"))
    data = {"custom_id": "pick", "component_type": 6, "values": ["11", "12"],
            "resolved": {"roles": {"11": {"name": "VIP"}}}}
    action, details = audit_events.describe_interaction(_inter(discord.InteractionType.component, data, message=msg))
    assert action == "menu"
    assert details["libellé"] == "Choisir un rôle"
    assert details["choix"] == ["VIP", "12"]


def test_modal_fields_use_labels_and_mask_secrets():
    modal = NS(title="Ouvrir un ticket", children=[
        NS(custom_id="a1", label="Sujet"), NS(custom_id="a2", label="Ton token"),
    ])
    data = {"custom_id": "ticket:open:3", "components": [
        {"type": 1, "components": [{"type": 4, "custom_id": "a1", "value": "x" * 5000}]},
        {"type": 18, "component": {"type": 4, "custom_id": "a2", "value": "abc"}},
        {"type": 1, "components": [{"type": 4, "custom_id": "sans-libelle", "value": "brut"}]},
    ]}
    action, details = audit_events.describe_interaction(
        _inter(discord.InteractionType.modal_submit, data, modal=modal))
    assert action == "formulaire" and details["libellé"] == "Ouvrir un ticket"
    champs = details["champs"]
    assert len(champs["Sujet"]) == MAX_VALUE_LEN + 1 and champs["Sujet"].endswith("…")
    assert champs["Ton token"] == "[masqué]"
    assert champs["sans-libelle"] == "brut"


def test_modal_gone_falls_back_to_custom_ids():
    data = {"custom_id": "m", "components": [{"type": 1, "components": [{"type": 4, "custom_id": "f", "value": "v"}]}]}
    action, details = audit_events.describe_interaction(_inter(discord.InteractionType.modal_submit, data))
    assert details == {"custom_id": "m", "champs": {"f": "v"}}


def test_record_interaction_writes_row(monkeypatch):
    calls = []

    async def record(**kw):
        calls.append(kw)
        return 1

    monkeypatch.setattr(audit_events, "record", record)
    msg = _message(NS(custom_id="b", label="Publier"))
    asyncio.run(audit_events.record_interaction(
        _inter(discord.InteractionType.component, {"custom_id": "b", "component_type": 2}, message=msg)))
    [row] = calls
    assert (row["kind"], row["action"], row["source"]) == ("interaction", "bouton", "hermes")
    assert (row["actor_id"], row["channel_id"], row["channel_name"]) == (42, 300, "tickets")


def test_record_interaction_skips_commands_bots_and_errors(monkeypatch):
    calls = []

    async def record(**kw):
        calls.append(kw)

    monkeypatch.setattr(audit_events, "record", record)
    cmd = _inter(discord.InteractionType.application_command, {"name": "x"})
    bot = _inter(discord.InteractionType.component, {"custom_id": "b", "component_type": 2}, bot=True)
    broken = NS(type=discord.InteractionType.component, data=None, user=NS(id=1, bot=False))  # pas de message
    for inter in (cmd, bot, broken):
        asyncio.run(audit_events.record_interaction(inter))
    assert calls == []


def test_dm_interaction_has_no_channel(monkeypatch):
    calls = []

    async def record(**kw):
        calls.append(kw)

    monkeypatch.setattr(audit_events, "record", record)
    asyncio.run(audit_events.record_interaction(
        _inter(discord.InteractionType.component, {"custom_id": "b", "component_type": 2}, guild=False)))
    assert calls[0]["channel_id"] is None


def test_modal_masks_french_secret_labels_and_reads_ui_label():
    modal = NS(title="Clés", children=[
        NS(custom_id="p", label="Mot de passe"),
        NS(custom_id=None, label=None, text="Ta clé", component=NS(custom_id="k")),
        NS(custom_id=None, label=None, text="Pseudo", component=NS(custom_id="n")),
    ])
    data = {"custom_id": "keys", "components": [
        {"type": 1, "components": [{"type": 4, "custom_id": "p", "value": "hunter2"}]},
        {"type": 18, "component": {"type": 4, "custom_id": "k", "value": "abc"}},
        {"type": 18, "component": {"type": 4, "custom_id": "n", "value": "Bob"}},
    ]}
    _, details = audit_events.describe_interaction(_inter(discord.InteractionType.modal_submit, data, modal=modal))
    assert details["champs"] == {"Mot de passe": "[masqué]", "Ta clé": "[masqué]", "Pseudo": "Bob"}
