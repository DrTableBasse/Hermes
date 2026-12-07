"""/confess ne laisse aucune trace publique de son auteur : ni compteur, ni succès."""
import asyncio
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from utils import logging as hermes_logging  # noqa: E402


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_confess_is_journaled_but_never_counted():
    body = _read("main.py").split("async def on_app_command_completion")[1].split("bot.tree.on_error")[0]
    skip = body.index("if command.name == 'confess':")
    assert body.index("await record_command(") < skip < body.index("command_stats_manager.increment")
    assert "confess_count" not in body


def test_the_achievement_is_gone_from_the_schema():
    assert "confess_count" not in _read("..", "db", "init.sql")
    assert "confess_count" not in _read("..", "db", "bulk_achievements.sql")
    migration = _read("..", "db", "migrations", "061_confess_anonyme.sql")
    assert "DELETE FROM achievements WHERE condition_type = 'confess_count'" in migration
    assert "DELETE FROM user_command_stats WHERE command_name = 'confess'" in migration
    assert migration.index("DELETE FROM role_rules") < migration.index("DELETE FROM achievements")
    assert "DELETE FROM user_notifications" in migration


def test_the_author_never_falls_back_to_the_general_log_channel(monkeypatch):
    sent = []

    async def fake_send(channel, embed):
        sent.append(channel)

    async def general(guild, key):
        raise AssertionError("repli sur le journal général")

    monkeypatch.delenv("CONFESSION_LOG_CHANNEL_ID", raising=False)
    monkeypatch.setattr(hermes_logging, "_send_embed", fake_send)
    monkeypatch.setattr(hermes_logging.settings, "configured_channel", general)
    asyncio.run(hermes_logging.log_confession(NS(get_guild=lambda _: None, get_channel=lambda _: None), 42, "aveu"))
    assert sent in ([], [None])
