"""API interne : événements."""
import asyncio
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

import api  # noqa: E402
from utils import community_events_flow as flow  # noqa: E402


def test_routes_reach_the_flow(monkeypatch):
    calls = []

    def fake(name, result):
        async def call(*a, **kw):
            calls.append((name, a, kw))
            return result
        return call

    monkeypatch.setattr(api, "_get_guild", lambda: "guild")
    for name, result in (("create", {"status": "ok", "id": 1}), ("modify", {"status": "ok", "id": 1}),
                         ("cancel", {"status": "ok", "id": 1}), ("signup", "full")):
        monkeypatch.setattr(flow, name, fake(name, result))
    when = datetime.fromisoformat("2026-12-10T21:00:00+01:00")
    asyncio.run(api.community_event_create(api.CommunityEventIn(
        actor_id=9, title="T", starts_at=when, minutes=60)))
    asyncio.run(api.community_event_update(1, api.CommunityEventPatch(capacity=None)))
    asyncio.run(api.community_event_cancel(1))
    answer = asyncio.run(api.community_event_signup(1, api.CommunitySignupIn(user_id=5, answer="yes")))
    assert answer == {"status": "full"}
    assert calls[0][1] == ("guild", 9) and calls[0][2]["starts_at"] == when
    assert calls[1][1] == ("guild", 1, {"capacity": None})
    assert calls[2][1] == ("guild", 1) and calls[3][1] == ("guild", 1, 5, "yes")


def test_naive_date_is_refused(monkeypatch):
    monkeypatch.setattr(api, "_get_guild", lambda: "guild")
    with pytest.raises(HTTPException) as error:
        asyncio.run(api.community_event_create(api.CommunityEventIn(
            actor_id=9, title="T", starts_at=datetime(2026, 12, 10), minutes=60)))
    assert error.value.status_code == 422
