"""Logique des commandes /automod : écriture en base puis rechargement du cog de détection."""
import asyncio
import dataclasses
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.moderation import automod_commands as ac  # noqa: E402
from utils.moderation import automod_store  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402

run = asyncio.run


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


@pytest.fixture
def env(monkeypatch):
    state = Obj(saved=[], reloaded=[], cfg=AutomodConfig.default())

    async def load_config(gid):
        return state.cfg

    async def save_config(gid, **fields):
        state.saved.append((gid, fields))
        state.cfg = dataclasses.replace(state.cfg, **fields)

    async def reload_config(gid):
        state.reloaded.append(gid)

    async def array_add(gid, column, value):
        state.saved.append((gid, ("add", column, value)))
        current = list(getattr(state.cfg, column))
        if value not in current:
            state.cfg = dataclasses.replace(state.cfg, **{column: tuple(current + [value])})

    async def array_remove(gid, column, value):
        state.saved.append((gid, ("remove", column, value)))
        state.cfg = dataclasses.replace(state.cfg, **{column: tuple(v for v in getattr(state.cfg, column) if v != value)})

    monkeypatch.setattr(automod_store, "load_config", load_config)
    monkeypatch.setattr(automod_store, "save_config", save_config)
    monkeypatch.setattr(automod_store, "array_add", array_add)
    monkeypatch.setattr(automod_store, "array_remove", array_remove)
    bot = Obj(get_cog=lambda n: Obj(reload_config=reload_config) if n == "AutomodCog" else None)
    return state, ac.AutomodCommands(bot)


def test_detection_off_writes_column_and_reloads(env):
    state, cmds = env
    run(cmds.apply_detection(1, "mot", False))
    assert state.saved == [(1, {"words_enabled": False})] and state.reloaded == [1]


def test_detection_unknown_name_rejected(env):
    state, cmds = env
    with pytest.raises(ValueError):
        run(cmds.apply_detection(1, "inconnue", True))
    assert state.saved == []


def test_add_word_deduplicates_case_insensitively(env):
    state, cmds = env
    run(cmds.apply_word(1, "Bad", add=True))
    run(cmds.apply_word(1, "bad", add=True))
    assert state.cfg.blocked_words == ("Bad",)


def test_remove_word(env):
    state, cmds = env
    run(cmds.apply_word(1, "bad", add=True))
    assert run(cmds.apply_word(1, "BAD", add=False)) is True
    assert state.cfg.blocked_words == ()
    assert run(cmds.apply_word(1, "bad", add=False)) is False


def test_exemption_channel_and_role(env):
    state, cmds = env
    run(cmds.apply_exemption(1, "salon", 100, add=True))
    run(cmds.apply_exemption(1, "role", 50, add=True))
    run(cmds.apply_exemption(1, "salon", 100, add=False))
    assert state.cfg.exempt_channel_ids == () and state.cfg.exempt_role_ids == (50,)


def test_thresholds_only_given_values_are_written(env):
    state, cmds = env
    run(cmds.apply_thresholds(1, strikes=3, spam_messages=8))
    assert state.saved[-1] == (1, {"strike_threshold": 3, "spam_threshold": 8})


def test_thresholds_out_of_bounds_rejected(env):
    state, cmds = env
    with pytest.raises(ValueError):
        run(cmds.apply_thresholds(1, strikes=0))
    with pytest.raises(ValueError):
        run(cmds.apply_thresholds(1, window_days=400))
    assert state.saved == []


def test_word_and_exemption_edits_use_atomic_array_operations(env):
    state, cmds = env
    run(cmds.apply_word(1, "zut", add=True))
    run(cmds.apply_exemption(1, "role", 50, add=True))
    run(cmds.apply_exemption(1, "salon", 100, add=True))
    run(cmds.apply_exemption(1, "salon", 100, add=False))
    ops = [s for _, s in state.saved if isinstance(s, tuple)]
    assert ("add", "blocked_words", "zut") in ops and ("add", "exempt_role_ids", 50) in ops
    assert ("remove", "exempt_channel_ids", 100) in ops
    assert not any(isinstance(s, dict) and ("blocked_words" in s or "exempt_role_ids" in s) for _, s in state.saved)
