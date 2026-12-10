"""Message à la personne quand le bot plante."""
import asyncio
import importlib
import logging
import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
from discord import app_commands

from utils import crash_notice

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT = "Le bot s'est viandé, ouvre un ticket sur le salon #nous-contacter pour contacter le staff !"


def run(coro):
    return asyncio.run(coro)


def interaction(done=False):
    it = MagicMock()
    it.guild = SimpleNamespace(id=1)
    it.response.is_done.return_value = done
    it.response.send_message = AsyncMock()
    it.followup.send = AsyncMock()
    return it


def panel(monkeypatch, **kwargs):
    fetch = AsyncMock(**kwargs)
    monkeypatch.setattr(crash_notice.db_manager, "fetchrow", fetch)
    return fetch


def test_text_uses_panel_channel(monkeypatch):
    panel(monkeypatch, return_value={"channel_id": 42})
    assert run(crash_notice.crash_text(SimpleNamespace(id=1))) == DEFAULT.replace("#nous-contacter", "<#42>")


def test_text_falls_back_when_database_fails(monkeypatch):
    panel(monkeypatch, side_effect=RuntimeError("base"))
    assert run(crash_notice.crash_text(SimpleNamespace(id=1))) == DEFAULT


def test_tell_answers_privately(monkeypatch):
    panel(monkeypatch, return_value=None)
    it = interaction()
    run(crash_notice.tell(it))
    it.response.send_message.assert_awaited_once_with(DEFAULT, ephemeral=True)


def test_tell_uses_followup_when_already_answered(monkeypatch):
    panel(monkeypatch, return_value=None)
    it = interaction(done=True)
    run(crash_notice.tell(it, "Vérifie ton /portefeuille."))
    it.followup.send.assert_awaited_once_with("Vérifie ton /portefeuille.\n" + DEFAULT, ephemeral=True)
    it.response.send_message.assert_not_awaited()


def test_tell_never_raises(monkeypatch, caplog):
    panel(monkeypatch, return_value=None)
    it = interaction()
    it.response.send_message.side_effect = discord.NotFound(MagicMock(status=404, reason="x"), "expirée")
    run(crash_notice.tell(it))
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_guard_logs_and_tells(monkeypatch, caplog):
    tell = AsyncMock()
    monkeypatch.setattr(crash_notice, "tell", tell)

    @crash_notice.guard
    async def callback(self, it):
        raise RuntimeError("boum")

    it = interaction()
    run(callback(object(), it))
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].exc_info[0] is RuntimeError
    tell.assert_awaited_once_with(it)


def test_view_and_modal_errors_are_told(monkeypatch, caplog):
    tell = AsyncMock()
    monkeypatch.setattr(crash_notice, "tell", tell)
    crash_notice.install()

    async def scenario():
        await discord.ui.View().on_error(interaction(), RuntimeError("v"), MagicMock())
        await discord.ui.Modal(title="t").on_error(interaction(), RuntimeError("m"))

    run(scenario())
    assert tell.await_count == 2
    assert [r.exc_info[0] for r in caplog.records if r.levelno == logging.ERROR] == [RuntimeError] * 2


def test_every_dynamic_item_is_guarded():
    for folder in ("cogs", "utils"):
        for path in (ROOT / folder).rglob("*.py"):
            if "DynamicItem" not in path.read_text(encoding="utf-8"):
                continue
            importlib.import_module(".".join(path.relative_to(ROOT).with_suffix("").parts))
    ours = [c for c in discord.ui.DynamicItem.__subclasses__() if c.__module__.startswith(("cogs.", "utils."))]
    assert len(ours) >= 7
    assert [c.__name__ for c in ours if not getattr(c.callback, "__crash_guarded__", False)] == []


def test_refusals_are_not_crashes():
    command = MagicMock()
    command.name = "x"
    assert crash_notice.is_crash(app_commands.CheckFailure()) is False
    assert crash_notice.is_crash(app_commands.CommandOnCooldown(MagicMock(), 5)) is False
    assert crash_notice.is_crash(app_commands.CommandNotFound("x", [])) is False
    assert crash_notice.is_crash(app_commands.CommandInvokeError(command, ValueError())) is True


def test_unknown_prefix_command_is_ignored(caplog):
    from discord.ext import commands

    async def scenario():
        for error in (commands.CommandNotFound("play"), commands.CheckFailure(), commands.UserInputError()):
            await crash_notice.on_command_error(MagicMock(), error)

    run(scenario())
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    run(crash_notice.on_command_error(MagicMock(), commands.CommandInvokeError(ValueError("x"))))
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_frozen_database_does_not_delay_the_answer(monkeypatch):
    async def frozen(*args):
        await asyncio.sleep(30)

    monkeypatch.setattr(crash_notice.db_manager, "fetchrow", frozen)
    monkeypatch.setattr(crash_notice, "_LOOKUP_TIMEOUT", 0.05)
    it = interaction()
    run(asyncio.wait_for(crash_notice.tell(it), 2))
    it.response.send_message.assert_awaited_once_with(DEFAULT, ephemeral=True)


def test_tell_stays_private_after_a_public_defer(monkeypatch):
    """Le premier suivi après un defer() public reprend sa visibilité : on le consomme et on le retire."""
    panel(monkeypatch, return_value=None)
    it = interaction(done=True)
    it.response.type = discord.InteractionResponseType.deferred_channel_message
    placeholder = MagicMock(delete=AsyncMock())
    it.followup.send = AsyncMock(side_effect=[placeholder, None])
    run(crash_notice.tell(it))
    placeholder.delete.assert_awaited_once()
    assert it.followup.send.await_args_list[-1].args == (DEFAULT,)
    assert it.followup.send.await_args_list[-1].kwargs == {"ephemeral": True}


def test_tell_still_speaks_when_the_placeholder_cannot_be_removed(monkeypatch):
    panel(monkeypatch, return_value=None)
    it = interaction(done=True)
    it.response.type = discord.InteractionResponseType.deferred_channel_message
    placeholder = MagicMock(delete=AsyncMock(side_effect=discord.NotFound(MagicMock(status=404, reason="x"), "parti")))
    it.followup.send = AsyncMock(side_effect=[placeholder, None])
    run(crash_notice.tell(it))
    assert it.followup.send.await_args_list[-1].args == (DEFAULT,)
