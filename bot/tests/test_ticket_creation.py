"""Création de ticket sans interaction (réutilisée par l'automod)."""
import asyncio
import os
import sys

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.tickets import ticket_manager as tm  # noqa: E402

run = asyncio.run


class Obj:
    """Objet simple et hashable (SimpleNamespace ne l'est pas)."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeChannel:
    def __init__(self, id_=500):
        self.id = id_
        self.mention = "<#500>"
        self.sent = []

    async def send(self, **kwargs):
        self.sent.append(kwargs)


class FakeCategory:
    def __init__(self, forbidden=False):
        self.created = []
        self.channel = FakeChannel()
        self.forbidden = forbidden

    async def create_text_channel(self, **kwargs):
        if self.forbidden:
            raise discord.Forbidden(Obj(status=403, reason="no"), "no")
        self.created.append(kwargs)
        return self.channel


class FakeDb:
    def __init__(self):
        self.executed = []

    async def fetchval(self, query, *args):
        return 6

    async def execute(self, query, *args):
        self.executed.append((query, args))


def _setup(monkeypatch, category):
    db = FakeDb()
    monkeypatch.setattr(tm, "db_manager", db)
    monkeypatch.setattr(tm.settings, "get_int", lambda key, default=None: 42)
    guild = Obj(
        id=1,
        default_role=Obj(),
        me=Obj(),
        roles=[],
        get_channel=lambda cid: category if cid == 42 else None,
    )
    member = Obj(id=7, display_name="Jean Dupont", display_avatar=Obj(url="http://x/a.png"),
                 mention="<@7>")
    cog = tm.Tickets.__new__(tm.Tickets)
    cog.bot = Obj()
    return cog, guild, member, db


def test_member_keeps_write_access_in_ticket(monkeypatch):
    category = FakeCategory()
    cog, guild, member, db = _setup(monkeypatch, category)
    result = run(cog.create_ticket_channel(guild, member, "Automod", "dossier"))
    assert result is not None
    channel, number = result
    assert number == 7
    overwrites = category.created[0]["overwrites"]
    assert overwrites[member].send_messages is True
    assert overwrites[guild.default_role].read_messages is False
    assert any("INSERT INTO tickets" in q for q, _ in db.executed)


def test_extra_embeds_and_view_are_sent_with_welcome(monkeypatch):
    category = FakeCategory()
    cog, guild, member, _ = _setup(monkeypatch, category)
    extra = discord.Embed(title="Dossier")
    view = discord.ui.View()
    run(cog.create_ticket_channel(guild, member, "S", "D", extra_embeds=[extra], view=view))
    sent = category.channel.sent[0]
    assert sent["embeds"][-1] is extra and len(sent["embeds"]) == 2
    assert sent["view"] is view


def test_missing_category_returns_none(monkeypatch):
    cog, guild, member, _ = _setup(monkeypatch, None)
    assert run(cog.create_ticket_channel(guild, member, "S", "D")) is None


def test_forbidden_returns_none(monkeypatch):
    cog, guild, member, db = _setup(monkeypatch, FakeCategory(forbidden=True))
    assert run(cog.create_ticket_channel(guild, member, "S", "D")) is None
    assert db.executed == []


def test_channel_name_uses_the_given_prefix_and_defaults_to_ticket(monkeypatch):
    category = FakeCategory()
    cog, guild, member, _ = _setup(monkeypatch, category)
    run(cog.create_ticket_channel(guild, member, "S", "D"))
    run(cog.create_ticket_channel(guild, member, "S", "D", prefix="contestation"))
    assert category.created[0]["name"] == "ticket-jean-dupont"
    assert category.created[1]["name"] == "contestation-jean-dupont"


def test_answers_become_embed_fields_and_are_stored_with_the_type(monkeypatch):
    import json
    category = FakeCategory()
    cog, guild, member, db = _setup(monkeypatch, category)
    answers = [("Sujet", "Mon rang"), ("Description", "Il est faux"), ("Lien", "")]
    run(cog.create_ticket_channel(guild, member, "Support — Mon rang", "d",
                                  prefix="support", type_id=3, answers=answers))
    sent = category.channel.sent[0]
    names = [f.name for f in sent["embeds"][0].fields]
    assert "Sujet" in names and "Description" in names and "Lien" not in names  # réponse vide omise
    values = {f.name: f.value for f in sent["embeds"][0].fields}
    assert values["Description"] == "Il est faux"
    query, args = next(x for x in db.executed if "INSERT INTO tickets" in x[0])
    assert 3 in args and json.loads(args[-1]) == [["Sujet", "Mon rang"], ["Description", "Il est faux"], ["Lien", ""]]
    mentions = sent["allowed_mentions"]
    assert mentions.everyone is False and mentions.roles is False


def test_answer_text_cannot_ping_anyone_through_the_welcome_message(monkeypatch):
    category = FakeCategory()
    cog, guild, member, _ = _setup(monkeypatch, category)
    run(cog.create_ticket_channel(guild, member, "S", "d", type_id=1,
                                  answers=[("Sujet", "@everyone <@&123>")]))
    sent = category.channel.sent[0]
    assert sent["content"] == member.mention
    assert sent["allowed_mentions"].everyone is False
