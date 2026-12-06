"""API interne : salons loués."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import api  # noqa: E402
from utils.economy import voice_rooms as rooms  # noqa: E402


def test_renew_abandon_and_end_reach_the_bot(monkeypatch):
    calls = []

    def fake(name, result):
        async def call(*a):
            calls.append((name, a))
            return result
        return call

    monkeypatch.setattr(api, "_get_guild", lambda: "guild")
    monkeypatch.setattr(rooms, "renew", fake("renew", {"status": "renewed"}))
    monkeypatch.setattr(rooms, "abandon", fake("abandon", {"status": "abandoned"}))
    monkeypatch.setattr(rooms, "end", fake("end", True))
    asyncio.run(api.voice_room_renew(api.VoiceRoomMemberIn(user_id=1)))
    asyncio.run(api.voice_room_abandon(api.VoiceRoomMemberIn(user_id=1)))
    assert asyncio.run(api.voice_room_end(7)) == {"ended": True}
    assert calls == [("renew", ("guild", 1)), ("abandon", (1,)), ("end", ("guild", 7, "staff"))]
