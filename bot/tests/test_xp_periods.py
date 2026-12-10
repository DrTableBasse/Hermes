"""XP de la semaine et du mois : remise à zéro quand la période a changé, en jour de Paris."""
import asyncio
from datetime import date

import pytest

from utils import database


class Db:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))


@pytest.mark.parametrize("today,monday,first", [
    (date(2026, 12, 10), date(2026, 12, 7), date(2026, 12, 1)),   # un jeudi : la boucle n'attend plus un lundi
    (date(2027, 2, 1), date(2027, 2, 1), date(2027, 2, 1)),
    (date(2027, 1, 2), date(2026, 12, 28), date(2027, 1, 1)),     # semaine à cheval sur deux années
])
def test_only_counters_of_a_past_period_are_reset(monkeypatch, today, monday, first):
    monkeypatch.setattr(database, "streak_day", lambda: today)
    db = Db()
    asyncio.run(database.XPManager(db).reset_periods())
    (weekly, week_args), (monthly, month_args) = db.calls
    assert "weekly_xp = 0" in weekly and "week_start < $1" in weekly and week_args == (monday,)
    assert "monthly_xp = 0" in monthly and "month_start < $1" in monthly and month_args == (first,)
    assert "total_xp" not in weekly + monthly
