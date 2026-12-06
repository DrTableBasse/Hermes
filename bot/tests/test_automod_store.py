"""Accès base de l'automod : SQL et arguments capturés via un faux db_manager."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.moderation import automod_store  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402


class FakeDb:
    def __init__(self, row=None, rows=None, val=None):
        self.calls = []
        self.row, self.rows, self.val = row, rows or [], val

    async def fetchrow(self, query, *args):
        self.calls.append(("fetchrow", query, args))
        return self.row

    async def fetch(self, query, *args):
        self.calls.append(("fetch", query, args))
        return self.rows

    async def fetchval(self, query, *args):
        self.calls.append(("fetchval", query, args))
        return self.val

    async def execute(self, query, *args):
        self.calls.append(("execute", query, args))
        return "OK"


run = asyncio.run


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb()
    monkeypatch.setattr(automod_store, "db_manager", fake)
    return fake


def test_load_config_without_row_gives_defaults(db):
    assert run(automod_store.load_config(1)) == AutomodConfig.default()
    assert db.calls[0][2] == (1,)


def test_load_config_reads_row(db):
    db.row = {"strike_threshold": 3, "blocked_words": ["x"]}
    cfg = run(automod_store.load_config(1))
    assert cfg.strike_threshold == 3 and cfg.blocked_words == ("x",)


def test_log_infraction_writes_delete_action(db):
    run(automod_store.log_infraction(1, 2, "mot", "mot bloqué : x", 3))
    kind, sql, args = db.calls[0]
    assert "automod_logs" in sql
    assert args == (1, 2, "delete", "mot: mot bloqué : x", 3)


def test_count_strikes_uses_window_and_last_decision(db):
    db.val = 4
    assert run(automod_store.count_strikes(1, 2, 7)) == 4
    _, sql, args = db.calls[0]
    assert "decided_at" in sql and "automod_cases" in sql
    assert args == (1, 2, 7)


def test_close_case_writes_status_and_decision(db):
    run(automod_store.close_case(9, "Alice", "lifted"))
    _, sql, args = db.calls[0]
    assert "status" in sql and "decided_at" in sql
    assert args == (9, "Alice", "lifted")


def test_close_case_rejects_unknown_decision(db):
    with pytest.raises(ValueError):
        run(automod_store.close_case(9, "Alice", "oops"))


def test_open_case_returns_id(db):
    db.val = 12
    assert run(automod_store.open_case(1, 2, 3)) == 12
    assert db.calls[0][2] == (1, 2, 3, [])


def test_get_open_case_filters_on_open(db):
    run(automod_store.get_open_case(1, 2))
    _, sql, args = db.calls[0]
    assert "status = 'open'" in sql and args == (1, 2)


def test_cases_due_reminder_binds_hours(db):
    run(automod_store.cases_due_reminder(24))
    _, sql, args = db.calls[0]
    assert "last_reminder_at" in sql and args == (24,)


def test_save_config_upserts_only_whitelisted_columns(db):
    run(automod_store.save_config(1, strike_threshold=3, words_enabled=False))
    _, sql, args = db.calls[0]
    assert "ON CONFLICT (guild_id) DO UPDATE" in sql
    assert "strike_threshold" in sql and "words_enabled" in sql
    assert args[0] == 1 and set(args[1:]) == {3, False}


def test_save_config_rejects_unknown_column(db):
    with pytest.raises(ValueError):
        run(automod_store.save_config(1, **{"bad_col; DROP TABLE x": 1}))
    assert db.calls == []


def test_array_add_is_one_atomic_statement_and_skips_known_values(db):
    run(automod_store.array_add(1, "blocked_words", "zut"))
    kind, sql, args = db.calls[0]
    assert kind == "execute" and "array_append" in sql and "ON CONFLICT (guild_id) DO UPDATE" in sql
    assert "ANY" in sql and args == (1, "zut")


def test_array_remove_is_atomic(db):
    run(automod_store.array_remove(1, "exempt_role_ids", 50))
    _, sql, args = db.calls[0]
    assert "array_remove" in sql and args == (1, 50)


def test_array_ops_reject_unknown_columns(db):
    with pytest.raises(ValueError):
        run(automod_store.array_add(1, "enabled; DROP TABLE x", 1))
    assert db.calls == []


def test_open_case_stores_locked_channels(db):
    db.val = 5
    run(automod_store.open_case(1, 2, 3, [10, 11]))
    assert db.calls[0][2] == (1, 2, 3, [10, 11]) and "locked_channel_ids" in db.calls[0][1]
