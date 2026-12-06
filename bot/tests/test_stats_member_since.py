"""Pied de /stats : « Membre depuis … » lu dans member_tenure, repli sur l'arrivée Discord."""
import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace as N

import pytest

from cogs.gamification import stats as stats_module
from utils.access import command_manager

TODAY = date(2026, 12, 5)
RECORDED = datetime(2022, 3, 12, 10, tzinfo=timezone.utc)
DISCORD = datetime(2025, 1, 10, 12, tzinfo=timezone.utc)


def footer(monkeypatch, recorded, discord_joined):
    async def value(result):
        return result

    class Db:
        async def fetchval(self, query, *args):
            if "member_tenure" in query:
                assert args == (42,)
                return recorded
            return 1

    monkeypatch.setattr(command_manager.CommandStatusManager, "get", lambda *a, **k: value(True))
    monkeypatch.setattr(stats_module, "paris_today", lambda: TODAY, raising=False)
    monkeypatch.setattr(stats_module, "db_manager", Db())
    for name, method, result in (
        ("voice_manager", "get_user", None),
        ("message_stats_manager", "get_total", 0),
        ("xp_manager", "get_user_xp", None),
        ("bump_manager", "get_count", 0),
        ("invite_manager", "get_count", 0),
    ):
        monkeypatch.setattr(stats_module, name, N(**{method: lambda *a, r=result: value(r)}))
    monkeypatch.setattr(stats_module, "streak_manager", N(
        get_streak=lambda *a: value(None), get_message_streak=lambda *a: value(None)))

    sent = []

    async def send(**kwargs):
        sent.append(kwargs["embed"])

    async def defer():
        pass

    target = N(id=42, display_name="Kéfir", joined_at=discord_joined,
               display_avatar=N(url="https://cdn.discordapp.com/a.png"))
    interaction = N(command=N(qualified_name="stats"), guild_id=1, user=target,
                    response=N(defer=defer), followup=N(send=send))
    cog = stats_module.StatsCog(bot=None)
    asyncio.run(cog.stats_cmd.callback(cog, interaction))
    return sent[0].footer.text


@pytest.mark.parametrize("recorded, discord_joined, expected", [
    (RECORDED, DISCORD, "Membre depuis le 12/03/2022 (4 ans)  ·  Hermes · SaucisseLand"),
    (None, DISCORD, "Membre depuis le 10/01/2025 (1 an)  ·  Hermes · SaucisseLand"),
    (None, None, "Hermes · SaucisseLand"),
])
def test_stats_footer(monkeypatch, recorded, discord_joined, expected):
    assert footer(monkeypatch, recorded, discord_joined) == expected
