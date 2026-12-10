"""Le site des actualités anime en panne n'est pas une panne du bot : pas d'alerte."""
import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import requests

from cogs.utilities import anime


def down():
    raise requests.ConnectionError("site muet")


def cog(monkeypatch):
    monkeypatch.setattr(anime, "_fetch_articles", down)
    monkeypatch.setattr(anime.settings, "get", lambda key: 1)
    return SimpleNamespace(_news_channel=AsyncMock(return_value=MagicMock()), _send_articles=AsyncMock())


def test_daily_check_only_warns(monkeypatch, caplog):
    asyncio.run(anime.AnimeCog.anime_check.coro(cog(monkeypatch)))
    assert [r.levelno for r in caplog.records if r.levelno >= logging.WARNING] == [logging.WARNING]


def test_command_tells_the_site_is_silent(monkeypatch):
    interaction = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.followup.send = AsyncMock()
    asyncio.run(anime.AnimeCog.check_articles.callback.__wrapped__(cog(monkeypatch), interaction))
    assert "ne répond pas" in interaction.followup.send.await_args.args[0]
