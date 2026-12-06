"""Défauts trouvés pendant les essais du 2026-12-04."""
import asyncio
import inspect
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402


@pytest.mark.parametrize("method", ["update_voice_streak", "update_message_streak"])
def test_first_streak_day_counts_in_the_record(method):
    from utils.core.database import StreakManager
    seen = []

    async def execute(sql, *a):
        seen.append(sql)

    async def fetchrow(sql, *a):
        from utils.core.database import streak_day
        return {"last_active_date": streak_day(), "last_message_date": streak_day(), "current_streak": 1,
                "max_streak": 1, "xp_multiplier": 1.0, "messages_today": 1}

    asyncio.run(getattr(StreakManager(NS(execute=execute, fetchrow=fetchrow)), method)(1))
    assert "max_streak" in seen[0] and seen[0].lstrip().startswith("INSERT")


@pytest.mark.parametrize("command", ["portefeuille", "boutique", "pieces"])
def test_shop_commands_acknowledge_before_working(monkeypatch, command):
    from cogs.economy import shop as cog
    calls = []

    def record(name, result=None):
        async def call(*a, **k):
            calls.append(name)
            return result
        return call

    monkeypatch.setattr(cog, "shop", NS(
        balance=record("db", 3), mark_infinite=record("db", False), enabled_items=record("db", []),
        staff_move=record("db", {"applied": 1, "balance": 4}), shown=lambda a, i: str(a), DAILY_CAP=5))
    interaction = NS(user=NS(id=1, display_name="s"), response=NS(defer=record("defer")), followup=NS(send=record("send")))
    args = (NS(id=2, display_name="x"), 1, "motif") if command == "pieces" else ()
    asyncio.run(inspect.unwrap(getattr(cog.ShopCog, command).callback)(NS(), interaction, *args))
    assert calls[0] == "defer" and calls[-1] == "send"


@pytest.mark.parametrize("price,expected", [(1, "(1 pièce l'un)"), (5, "(5 pièces l'un)")])
def test_ticket_price_plural(price, expected):
    from cogs.economy.gambling import AmountModal

    async def build():
        return AmountModal({"id": 1, "kind": "raffle", "ticket_price": price, "max_per_user": 3}, 0)

    assert expected in asyncio.run(build()).amount.label
