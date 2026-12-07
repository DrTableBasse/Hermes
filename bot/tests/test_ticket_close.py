"""Fermeture d'un ticket (bouton Discord et site) : transcription, statut, salon."""
import asyncio
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402

from utils import ticket_close as tc  # noqa: E402

TICKET = {"id": 3, "user_id": 9, "subject": "Support", "ticket_number": 23}


class Db:
    def __init__(self):
        self.status, self.writes = "open", []

    async def fetchrow(self, query, *args):
        await asyncio.sleep(0)
        return TICKET if self.status == "open" else None

    async def execute(self, query, *args):
        self.writes.append((query, args))
        self.status = "closed"


class Channel:
    def __init__(self, cid=55):
        self.id, self.name, self.sent, self.renamed = cid, "ticket-jean", [], None
        self.guild = NS(name="SaucisseLand")

    async def history(self, **kwargs):
        yield NS(author=NS(display_name="Jean", bot=False), content="Bonjour", embeds=[], attachments=[],
                 created_at=datetime(2026, 12, 7, tzinfo=timezone.utc))

    async def send(self, **kwargs):
        self.sent.append(kwargs)

    async def edit(self, name):
        self.renamed = name


def not_found():
    return discord.NotFound(NS(status=404, reason="x"), "x")


class Guild:
    def __init__(self, channel, transcripts, fetched=None):
        self.channels = {c.id: c for c in (channel, transcripts) if c}
        self.fetched = fetched

    def get_channel(self, cid):
        return self.channels.get(cid)

    async def fetch_channel(self, cid):
        raise self.fetched or not_found()

    def get_member(self, uid):
        return NS(display_name="Jean Dupont", mention="<@9>")


@pytest.fixture
def env(monkeypatch):
    db = Db()
    pending = {"value": False}

    async def pending_in(cid):
        return pending["value"]

    monkeypatch.setattr(tc, "db_manager", db)
    monkeypatch.setattr(tc.ads, "pending_in", pending_in)
    channel, transcripts = Channel(), Channel(tc.TICKET_TRANSCRIPT_ID)
    return NS(db=db, pending=pending, channel=channel, transcripts=transcripts,
              guild=Guild(channel, transcripts))


def close(guild):
    return tc.close(guild, 55, closed_by="<@5> (via le site)", footer="Fermé par Ricardo (via le site)")


def test_closing_saves_the_transcript_renames_and_announces(env):
    assert asyncio.run(close(env.guild)) == "closed"
    query, args = env.db.writes[0]
    assert "status = 'closed'" in query and args[0] == 3 and "Bonjour" in args[1]
    sent = env.transcripts.sent[0]
    assert sent["file"].filename.startswith("ticket-0023-")
    assert {f.name: f.value for f in sent["embed"].fields}["Fermé par"] == "<@5> (via le site)"
    assert env.channel.renamed == "ticket-jean-dupont✅"
    assert env.channel.sent[0]["embed"].footer.text == "Fermé par Ricardo (via le site)"


def test_two_simultaneous_closings_send_one_transcript(env):
    async def both():
        return await asyncio.gather(close(env.guild), close(env.guild))

    assert sorted(asyncio.run(both())) == ["closed", "not_open"]
    assert len(env.transcripts.sent) == 1


def test_a_channel_deleted_by_hand_closes_without_transcript(env):
    assert asyncio.run(close(Guild(None, env.transcripts))) == "closed"
    query, args = env.db.writes[0]
    assert "channel_deleted_at = NOW()" in query and args == (3,)
    assert env.transcripts.sent == []


def test_an_unreachable_discord_does_not_close_the_ticket(env):
    down = discord.HTTPException(NS(status=500, reason="x"), "x")
    with pytest.raises(discord.HTTPException):
        asyncio.run(close(Guild(None, env.transcripts, fetched=down)))
    assert env.db.writes == []


def test_a_refused_transcript_keeps_the_ticket_open_and_can_be_retried(env):
    send = env.transcripts.send

    async def boom(**kwargs):
        raise discord.HTTPException(NS(status=500, reason="x"), "x")

    env.transcripts.send = boom
    with pytest.raises(discord.HTTPException):
        asyncio.run(close(env.guild))
    assert env.db.writes == []
    env.transcripts.send = send
    assert asyncio.run(close(env.guild)) == "closed"


def test_a_pending_ad_blocks_the_closing(env):
    env.pending["value"] = True
    assert asyncio.run(close(env.guild)) == "ad_pending"
    assert env.db.writes == [] and env.transcripts.sent == []


def test_a_refused_final_message_still_reports_the_closing(env):
    async def boom(**kwargs):
        raise discord.HTTPException(NS(status=500, reason="x"), "x")

    env.channel.send = boom
    assert asyncio.run(close(env.guild)) == "closed"
    assert env.db.status == "closed"
