"""Panneau de tickets : liste déroulante, formulaire par type, publication du message."""
import asyncio
import os
import sys
from types import SimpleNamespace as NS

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.tickets import ticket_manager as tm  # noqa: E402
from cogs.tickets import ticket_panel as tp  # noqa: E402
from utils.tickets import ticket_types as tt  # noqa: E402
from utils.access import command_permissions  # noqa: E402

run = asyncio.run


def ttype(tid=1, label="Support", slug="support", fields=None, emoji="🛠️", description="Aide"):
    return tt.TicketType(
        id=tid, slug=slug, label=label, emoji=emoji, description=description, prefix=slug, position=tid,
        enabled=True,
        fields=fields or [tt.TicketField("Sujet", True, False, "Résume"), tt.TicketField("Description", True, True, None)],
    )


# ── liste déroulante ─────────────────────────────────────────────────────────

def test_options_follow_the_types_with_emoji_and_short_description():
    types = [ttype(1), ttype(2, "Partenariat", "partenariat", description="x" * 200)]
    options = tp.build_options(types)
    assert [o.value for o in options] == ["1", "2"]
    assert options[0].label == "Support" and str(options[0].emoji) == "🛠️"
    assert len(options[1].description) <= 100


def test_view_is_persistent_and_uses_the_fixed_custom_id():
    view = tp.TicketPanelView([ttype(1)])
    assert view.timeout is None
    assert [c.custom_id for c in view.children] == ["ticket_panel_select"]
    assert tp.TicketPanelView([]).children[0].custom_id == "ticket_panel_select"  # enregistrement au démarrage


def test_view_caps_the_menu_at_25_types():
    view = tp.TicketPanelView([ttype(i, f"T{i}", f"t{i}") for i in range(1, 31)])
    assert len(view.children[0].options) == 25


# ── formulaire ───────────────────────────────────────────────────────────────

def test_modal_has_one_input_per_field_with_style_and_required_flag():
    modal = tp.TicketTypeModal(ttype(fields=[
        tt.TicketField("Sujet", True, False, "Résume"),
        tt.TicketField("Détails", False, True, None),
    ]))
    first, second = modal.children
    assert first.label == "Sujet" and first.required and first.style == discord.TextStyle.short
    assert first.max_length == 100 and first.placeholder == "Résume"
    assert second.style == discord.TextStyle.paragraph and not second.required and second.max_length == 1000
    assert modal.title == "Support"


def test_modal_title_and_labels_are_cut_to_the_discord_limit():
    modal = tp.TicketTypeModal(ttype(label="L" * 60, fields=[tt.TicketField("F" * 60, True, False, "p" * 150)]))
    assert len(modal.title) <= 45 and len(modal.children[0].label) <= 45
    assert len(modal.children[0].placeholder) <= 100


class Resp:
    def __init__(self):
        self.deferred, self.modals, self.sent = False, [], []

    async def defer(self, ephemeral=False):
        self.deferred = True

    async def send_modal(self, modal):
        self.modals.append(modal)

    async def send_message(self, text=None, **kw):
        self.sent.append(text)


class Followup:
    def __init__(self):
        self.sent = []

    async def send(self, text=None, **kw):
        self.sent.append(text)


def submit(monkeypatch, status, **extra):
    seen = {}

    async def fake_create(bot, guild, member, type_id, answers):
        seen["args"] = (type_id, list(answers))
        return tt.OpenResult(status, **extra)

    monkeypatch.setattr(tp, "create_ticket_from_type", fake_create)
    modal = tp.TicketTypeModal(ttype())
    for child, value in zip(modal.children, ["Mon rang", "Il est faux"]):
        child._value = value
    inter = NS(response=Resp(), followup=Followup(), client=NS(), guild=NS(id=1), user=NS(id=7))
    run(modal.on_submit(inter))
    return seen, inter


def test_submit_creates_the_ticket_with_answers_in_field_order(monkeypatch):
    seen, inter = submit(monkeypatch, "opened", channel=NS(mention="<#9>"))
    assert seen["args"] == (1, ["Mon rang", "Il est faux"])
    assert inter.response.deferred and "<#9>" in inter.followup.sent[0]


def test_every_status_has_a_clear_message_and_never_raises(monkeypatch):
    expectations = {
        "already": "déjà un ticket", "unavailable": "plus disponible", "failed": "administrateur",
    }
    for status, fragment in expectations.items():
        _, inter = submit(monkeypatch, status)
        assert fragment in inter.followup.sent[0].lower()
    _, inter = submit(monkeypatch, "invalid", errors=["« Sujet » est obligatoire."])
    assert "Sujet" in inter.followup.sent[0]


# ── choix dans la liste ──────────────────────────────────────────────────────

def select_env(monkeypatch, found):
    async def get_type(type_id):
        return found

    async def load_types(guild_id, only_enabled=True):
        return [ttype(1)]

    monkeypatch.setattr(tp, "get_type", get_type)
    monkeypatch.setattr(tp, "load_types", load_types)
    edits = []

    async def edit(**kw):
        edits.append(kw)

    inter = NS(response=Resp(), data={"values": ["1"]}, message=NS(edit=edit), guild=NS(id=1))
    return inter, edits


def test_choosing_a_type_opens_its_modal_and_resets_the_menu(monkeypatch):
    inter, edits = select_env(monkeypatch, ttype())
    view = tp.TicketPanelView([ttype()])
    run(view.children[0].callback(inter))
    assert isinstance(inter.response.modals[0], tp.TicketTypeModal)
    assert edits and "view" in edits[0]  # la sélection est effacée pour pouvoir rechoisir le même type


def test_choosing_a_type_deleted_meanwhile_answers_politely(monkeypatch):
    inter, _ = select_env(monkeypatch, None)
    view = tp.TicketPanelView([ttype()])
    run(view.children[0].callback(inter))
    assert inter.response.modals == [] and "plus disponible" in inter.response.sent[0].lower()


# ── publication ──────────────────────────────────────────────────────────────

class FakeMessage:
    def __init__(self, mid=77):
        self.id, self.edits, self.jump_url = mid, [], "https://discord.com/x"

    async def edit(self, **kw):
        self.edits.append(kw)


class FakeChannel:
    def __init__(self, cid=5, existing=None):
        self.id, self.sent, self.existing = cid, [], existing

    async def send(self, **kw):
        self.sent.append(kw)
        return FakeMessage(88)

    async def fetch_message(self, mid):
        if self.existing is None:
            raise discord.NotFound(NS(status=404, reason="x"), "gone")
        return self.existing


class PanelDb:
    def __init__(self, panel):
        self.panel, self.executed = panel, []

    async def fetchrow(self, q, *a):
        return self.panel

    async def execute(self, q, *a):
        self.executed.append((q, a))


def publish_env(monkeypatch, panel, types=(ttype(),)):
    db = PanelDb(panel)
    monkeypatch.setattr(tp, "db_manager", db)

    async def load_types(guild_id, only_enabled=True):
        return list(types)

    monkeypatch.setattr(tp, "load_types", load_types)
    return db


PANEL = {"id": 3, "channel_id": None, "message_id": None, "title": "Support", "description": "d", "color": 5793266, "footer": None}


def test_publish_without_a_panel_row_returns_none(monkeypatch):
    publish_env(monkeypatch, None)
    assert run(tp.publish_panel(NS(), NS(id=1), FakeChannel())) is None


def test_publish_sends_a_new_message_and_remembers_it(monkeypatch):
    db = publish_env(monkeypatch, dict(PANEL))
    channel = FakeChannel(5)
    message = run(tp.publish_panel(NS(), NS(id=1), channel))
    assert message.id == 88 and channel.sent[0]["view"].children
    assert any("UPDATE ticket_panels" in q and a[1:] == (5, 88) for q, a in db.executed)


def test_publish_edits_the_existing_message_in_the_same_channel(monkeypatch):
    existing = FakeMessage(77)
    publish_env(monkeypatch, dict(PANEL, channel_id=5, message_id=77))
    channel = FakeChannel(5, existing=existing)
    guild = NS(id=1, get_channel=lambda cid: channel)
    run(tp.publish_panel(NS(), guild))  # sans salon : reprend le salon enregistré
    assert existing.edits and channel.sent == []


def test_publish_creates_a_new_message_when_the_old_one_was_deleted(monkeypatch):
    publish_env(monkeypatch, dict(PANEL, channel_id=5, message_id=77))
    channel = FakeChannel(5, existing=None)
    message = run(tp.publish_panel(NS(), NS(id=1, get_channel=lambda cid: channel)))
    assert message.id == 88


def test_publish_with_no_known_channel_returns_none(monkeypatch):
    publish_env(monkeypatch, dict(PANEL))
    assert run(tp.publish_panel(NS(), NS(id=1, get_channel=lambda cid: None))) is None


def test_publish_without_active_types_posts_no_menu(monkeypatch):
    publish_env(monkeypatch, dict(PANEL), types=())
    channel = FakeChannel(5)
    run(tp.publish_panel(NS(), NS(id=1), channel))
    assert channel.sent[0]["view"] is None


# ── commande ─────────────────────────────────────────────────────────────────

def test_panel_command_lives_in_the_staff_group_and_is_admin_only():
    cmd = next(c for c in tm.Tickets.ticket_group.commands if c.name == "panneau")
    assert getattr(cmd.callback, command_permissions.ADMIN_ONLY_ATTR, False) is True


def test_the_cog_no_longer_exposes_newticket():
    from cogs.tickets import ticket_manager as tm
    top_level = {c.name for c in tm.Tickets.__cog_app_commands__}
    assert "newticket" not in top_level
    assert not hasattr(tm, "NewTicketModal")
    assert not hasattr(tm.Tickets, "_create_ticket")
