"""Routes automod du site : droits, validation, écriture en base, relais vers le bot."""
from datetime import datetime, timezone

import pytest

import bot_client
from limiter import limiter
from middleware import auth_middleware
from routes import automod

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def env(client, fake_db, monkeypatch):
    state = {"posts": [], "gets": [], "bot_down": False}
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def fake_post(path, json=None, timeout=1.5):
        state["posts"].append((path, json))
        if state["bot_down"]:
            return None
        return {"fixed": ["12"]} if path.endswith("/audit/fix") else {"ok": True}

    async def fake_get(path, timeout=1.5):
        state["gets"].append(path)
        return None if state["bot_down"] else {"gaps": []}

    monkeypatch.setattr(automod.bot_client, "bot_post", fake_post)
    monkeypatch.setattr(automod.bot_client, "bot_get", fake_get)
    state["client"], state["db"] = client, fake_db
    return state


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(perms=("moderation.view", "moderation.act", "settings.manage"), sub="9"):
        async def fake_session(token):
            return {"sub": sub, "is_admin": False, "is_redacteur": False, "permissions": frozenset(perms)}

        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


def test_config_requires_session(env):
    assert env["client"].get("/automod/config").status_code == 401


def test_config_requires_view_permission(env, as_user):
    as_user(perms=())
    assert env["client"].get("/automod/config").status_code == 403


def test_config_defaults_when_no_row(env, as_user):
    as_user()
    body = env["client"].get("/automod/config").json()
    assert body["strike_threshold"] == 5 and body["strike_window_days"] == 7
    assert body["spam_threshold"] == 6 and body["spam_window_seconds"] == 2
    assert body["mute_role_id"] == "777129457227923456"


def test_put_config_requires_settings_permission(env, as_user):
    as_user(perms=("moderation.view", "moderation.act"))
    assert env["client"].put("/automod/config", json={"strike_threshold": 3}).status_code == 403


@pytest.mark.parametrize("payload", [
    {"strike_threshold": 0}, {"strike_threshold": 51}, {"strike_window_days": 91},
    {"spam_threshold": 1}, {"spam_window_seconds": 31}, {"max_mentions": 0},
    {"blocked_words": ["x"] * 201}, {"blocked_words": ["y" * 65]}, {"mute_role_id": "abc"},
])
def test_put_config_out_of_bounds_422_and_nothing_written(env, as_user, payload):
    as_user()
    assert env["client"].put("/automod/config", json=payload).status_code == 422
    assert not [c for c in env["db"].calls if c[0] == "execute"]


def test_put_config_writes_only_given_fields_then_reloads_bot(env, as_user):
    as_user()
    r = env["client"].put("/automod/config", json={"strike_threshold": 3, "words_enabled": False,
                                                  "exempt_role_ids": ["50"]})
    assert r.status_code == 200 and r.json()["reloaded"] is True
    sql, args = [(c[1], c[2]) for c in env["db"].calls if c[0] == "execute"][0]
    assert "ON CONFLICT (guild_id) DO UPDATE" in sql
    assert "strike_threshold" in sql and "words_enabled" in sql and "spam_threshold" not in sql
    assert args[0] == 1 and 3 in args and False in args and [50] in args
    assert env["posts"] == [("/automod/reload", None)]


def test_put_config_bot_down_still_saves_and_says_not_reloaded(env, as_user):
    as_user()
    env["bot_down"] = True
    r = env["client"].put("/automod/config", json={"strike_threshold": 3})
    assert r.status_code == 200 and r.json()["reloaded"] is False


def test_logs_paginate_and_bind_parameters(env, as_user):
    as_user()
    row = {"id": 1, "user_id": 7, "username": "Jean", "action": "delete",
           "reason": "mot: x", "channel_id": 9, "created_at": NOW}
    env["db"].on("from automod_logs", lambda sql, *a: [row] if "select l.id" in sql.lower() else 25)
    body = env["client"].get("/automod/logs?page=2&limit=10&user_id=7").json()
    assert body["logs"][0]["user_id"] == "7" and body["page"] == 2
    sql, args = [(c[1], c[2]) for c in env["db"].calls if "from automod_logs" in c[1].lower()][0]
    assert "$2" in sql and 7 in args and 10 in args and 10 in args


def test_cases_list(env, as_user):
    as_user()
    env["db"].on("from automod_cases", [{"id": 4, "user_id": 7, "username": "Jean", "ticket_channel_id": 555,
                                         "status": "open", "opened_at": NOW, "decided_at": None,
                                         "decided_by": None, "decision": None}])
    body = env["client"].get("/automod/cases?status=open").json()
    assert body["cases"][0]["id"] == 4 and body["cases"][0]["ticket_channel_id"] == "555"


def test_lift_requires_act_permission(env, as_user):
    as_user(perms=("moderation.view",))
    assert env["client"].post("/automod/cases/4/lift").status_code == 403


def test_lift_unknown_case_404(env, as_user):
    as_user()
    assert env["client"].post("/automod/cases/99/lift").status_code == 404
    assert env["posts"] == []


def test_lift_relays_to_bot_with_actor_name(env, as_user):
    as_user()
    env["db"].on("from automod_cases where id", {"id": 4, "status": "open"})
    env["db"].on("from user_voice_data", {"name": "Alice"})
    r = env["client"].post("/automod/cases/4/lift")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert env["posts"] == [("/automod/cases/4/lift", {"actor_name": "Alice"})]


def test_lift_bot_down_502(env, as_user):
    as_user()
    env["db"].on("from automod_cases where id", {"id": 4, "status": "open"})
    env["bot_down"] = True
    assert env["client"].post("/automod/cases/4/kick").status_code == 502


def test_audit_relays_and_502_when_bot_down(env, as_user):
    as_user()
    assert env["client"].get("/automod/audit").json() == {"gaps": []}
    env["bot_down"] = True
    assert env["client"].get("/automod/audit").status_code == 502


def test_audit_fix_requires_settings_permission(env, as_user):
    as_user(perms=("moderation.view", "moderation.act"))
    assert env["client"].post("/automod/audit/fix").status_code == 403
    as_user()
    assert env["client"].post("/automod/audit/fix").json() == {"fixed": ["12"]}


def test_put_config_accepts_audit_excluded_categories(env, as_user):
    as_user()
    r = env["client"].put("/automod/config", json={"audit_excluded_category_ids": ["989815462755962890"]})
    assert r.status_code == 200
    sql, args = [(c[1], c[2]) for c in env["db"].calls if c[0] == "execute"][0]
    assert "audit_excluded_category_ids" in sql and [989815462755962890] in args


def test_config_defaults_include_empty_audit_exclusions(env, as_user):
    as_user()
    assert env["client"].get("/automod/config").json()["audit_excluded_category_ids"] == []


def test_put_config_can_clear_log_channel_and_mute_role(env, as_user):
    as_user()
    r = env["client"].put("/automod/config", json={"log_channel_id": None, "mute_role_id": None})
    assert r.status_code == 200
    sql, args = [(c[1], c[2]) for c in env["db"].calls if c[0] == "execute"][0]
    assert "log_channel_id" in sql and "mute_role_id" in sql
    assert args[1:] == (None, None) or list(args[1:]) == [None, None]


def test_put_config_explicit_null_on_a_non_nullable_field_is_ignored(env, as_user):
    as_user()
    r = env["client"].put("/automod/config", json={"strike_threshold": None, "words_enabled": False})
    assert r.status_code == 200
    sql = [c[1] for c in env["db"].calls if c[0] == "execute"][0]
    assert "strike_threshold" not in sql and "words_enabled" in sql


def test_audit_fix_logs_what_the_bot_reported(env, as_user, monkeypatch):
    import json

    as_user()

    def rows():
        return [(a[9], json.loads(a[7])) for m, sql, a in env["db"].calls
                if m == "execute" and "INSERT INTO audit_events" in sql]

    assert env["client"].post("/automod/audit/fix").status_code == 200
    assert rows() == [(True, {"salons corrigés": 1})]
    env["db"].calls.clear()

    async def odd(path, json=None, timeout=1.5):
        return {"ok": False, "error": "refusé"}

    monkeypatch.setattr(automod.bot_client, "bot_post", odd)
    assert env["client"].post("/automod/audit/fix").status_code == 200
    assert rows() == [(False, {"error": "refusé"})]
