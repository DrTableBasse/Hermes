"""Tombolas et paris joués depuis le site : mêmes droits de salon que sur Discord."""
import asyncio
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import site_events  # noqa: E402

END = datetime(2027, 1, 1, tzinfo=timezone.utc)


def channel(visible, private=False):
    return NS(permissions_for=lambda m: NS(view_channel=visible),
              type=discord.ChannelType.private_thread if private else discord.ChannelType.text)


CHANNELS = {10: channel(True), 20: channel(False), 30: channel(True, private=True)}
GUILD = NS(get_member=lambda i: NS(id=i) if i == 1 else None, get_channel_or_thread=CHANNELS.get)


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
