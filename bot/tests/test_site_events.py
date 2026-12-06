"""Tombolas et paris joués depuis le site : mêmes droits de salon que sur Discord."""
import asyncio
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils.economy import site_events  # noqa: E402

END = datetime(2027, 1, 1, tzinfo=timezone.utc)


async def fetch_message(i):
    if i == 404:
        raise discord.NotFound(NS(status=404, reason="x"), "supprimé")


def channel(visible, private=False, history=True, voice=False):
    kind = discord.ChannelType.voice if voice else discord.ChannelType.text
    return NS(permissions_for=lambda m: NS(view_channel=visible, read_message_history=history, connect=False),
              type=discord.ChannelType.private_thread if private else kind, fetch_message=fetch_message)


CHANNELS = {10: channel(True), 20: channel(False), 30: channel(True, private=True),
            40: channel(True, history=False), 50: channel(True, voice=True)}
def member(i, timed_out=False, pending=False):
    return NS(id=i, pending=pending, is_timed_out=lambda: timed_out)


MEMBERS = {1: member(1), 3: member(3, timed_out=True), 4: member(4, pending=True)}
ARCHIVED = channel(True)


async def fetch_channel(i):
    if i == 60:
        return ARCHIVED
    raise discord.NotFound(NS(status=404, reason="x"), "absent")


GUILD = NS(get_member=MEMBERS.get, get_channel_or_thread=CHANNELS.get, fetch_channel=fetch_channel)


def event(event_id, channel_id, **extra):
    return {"id": event_id, "kind": "bet", "title": "T", "options": ["a", "b"], "item_name": None, "pot": 5,
            "ticket_price": 1, "max_per_user": 20, "closes_at": END, "channel_id": channel_id, "message_id": 99,
            "created_by": 2, "status": "open", "expired": False, **extra}


@pytest.fixture
def fake(monkeypatch):
    rows = {1: event(1, 10), 2: event(2, 20), 3: event(3, 30), 4: event(4, 404), 5: event(5, 10, expired=True)}
    staked = []

    async def get(i):
        return rows.get(i)

    async def totals(i):
        return {1: 5}

    async def stake(*a):
        staked.append(a)
        return {"status": "ok", "balance": 7}

    async def fetch(sql, *a):
        if "wafi_stakes" in sql:
            return [{"event_id": 1, "choice": 1, "qty": 3}]
        return [{"id": i} for i in rows]

    monkeypatch.setattr(site_events, "events", NS(get=get, totals=totals, stake=stake))
    monkeypatch.setattr(site_events, "db_manager", NS(fetch=fetch))
    return staked


def test_only_events_of_visible_channels_are_listed(fake):
    listed = asyncio.run(site_events.listing(GUILD, 1))
    assert [e["id"] for e in listed] == [1]
    assert listed[0]["totals"] == [0, 5] and listed[0]["mine"] == {"choice": 1, "qty": 3}
    assert listed[0]["closes_at"] == END.isoformat() and listed[0]["creator"] is False


def test_a_stranger_to_the_server_sees_nothing(fake):
    assert asyncio.run(site_events.listing(GUILD, 8)) == []
    assert asyncio.run(site_events.stake(GUILD, 8, 1, 0, 1)) == {"status": "not_member"}


@pytest.mark.parametrize("event_id,status", [(2, "closed"), (3, "closed"), (4, "closed"), (5, "closed"), (77, "closed")])
def test_a_hidden_or_closed_event_cannot_be_played(fake, event_id, status):
    assert asyncio.run(site_events.stake(GUILD, 1, event_id, 0, 1)) == {"status": status}
    assert fake == []


def test_a_visible_event_is_played_with_the_sql_function(fake):
    assert asyncio.run(site_events.stake(GUILD, 1, 1, 1, 2)) == {"status": "ok", "balance": 7}
    assert fake == [(1, 1, 1, 2)]


@pytest.mark.parametrize("user_id", [3, 4])
def test_a_member_who_cannot_click_on_discord_cannot_play_here(fake, user_id):
    assert asyncio.run(site_events.listing(GUILD, user_id)) == []
    assert asyncio.run(site_events.stake(GUILD, user_id, 1, 0, 1)) == {"status": "not_member"}


@pytest.mark.parametrize("channel_id,status", [(40, "closed"), (50, "closed"), (60, "ok")])
def test_the_announcement_must_be_readable(fake, monkeypatch, channel_id, status):
    async def get(i):
        return event(1, channel_id)
    monkeypatch.setattr(site_events.events, "get", get)
    assert asyncio.run(site_events.stake(GUILD, 1, 1, 0, 1))["status"] == status


def test_the_stake_answers_without_waiting_for_the_announcement(monkeypatch):
    import api
    from cogs.economy import gambling

    async def stake(*a):
        return {"status": "ok", "balance": 1}

    async def slow(*a):
        await asyncio.sleep(60)

    monkeypatch.setattr(site_events, "stake", stake)
    monkeypatch.setattr(gambling, "refresh", slow)
    monkeypatch.setattr(api, "_get_guild", lambda: None)
    monkeypatch.setattr(api, "_get_bot", lambda: None)

    async def run():
        body = api.EventStakeIn(user_id=1, choice=0, qty=1)
        return await asyncio.wait_for(api.shop_event_stake(1, body), timeout=1)

    assert asyncio.run(run()) == {"status": "ok", "balance": 1}


def test_a_deleted_announcement_hides_the_event():
    assert asyncio.run(site_events._visible(GUILD, MEMBERS[1], event(1, 10)))
    assert not asyncio.run(site_events._visible(GUILD, MEMBERS[1], event(1, 10, message_id=404)))
