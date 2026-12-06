import asyncio
from datetime import date

from utils.core import database
from utils.core.embed_style import voice_time


def test_voice_time_has_a_single_shape():
    assert [voice_time(s) for s in (0, None, 119, 3600, 11100)] == ["0 h 00", "0 h 00", "0 h 01", "1 h 00", "3 h 05"]
    assert voice_time(3326 * 3600 + 41 * 60) == "3 326 h 41"


def test_broken_streaks_are_reset_with_the_paris_day(monkeypatch):
    calls = []

    class Db:
        async def execute(self, query, *args):
            calls.append((query, args))

    monkeypatch.setattr(database, "streak_day", lambda: date(2026, 12, 3))
    asyncio.run(database.StreakManager(Db()).expire_broken())
    assert len(calls) == 2
    assert "streak_shield" in calls[0][0] and "user_streaks" in calls[0][0]
    assert "user_message_streaks" in calls[1][0] and "max_streak" not in calls[0][0] + calls[1][0]
    assert all(args == (date(2026, 12, 3),) for _, args in calls)
