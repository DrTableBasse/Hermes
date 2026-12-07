"""Routes du site pour le rapport, les comptes à vérifier et les contestations."""
from datetime import datetime, timezone

import pytest

from limiter import limiter
from middleware import auth_middleware
from routes import modsuite

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def env(client, fake_db, monkeypatch):
    state = {"posts": [], "gets": [], "bot_down": False}
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def fake_post(path, json=None, timeout=1.5):
        state["posts"].append((path, json))
        return None if state["bot_down"] else {"ok": True}

    async def fake_get(path, timeout=1.5):
        state["gets"].append(path)
        return None if state["bot_down"] else {"infractions": {"spam": 2}, "top_members": []}

    monkeypatch.setattr(modsuite.bot_client, "bot_post", fake_post)
    monkeypatch.setattr(modsuite.bot_client, "bot_get", fake_get)
    state["client"], state["db"] = client, fake_db
    return state


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(perms=("moderation.view", "moderation.act"), sub="9"):
        async def fake_session(token):
            return {"sub": sub, "is_admin": False, "is_redacteur": False, "permissions": frozenset(perms)}

        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


@pytest.mark.parametrize("path", ["/modsuite/appeals", "/modsuite/checks", "/modsuite/report"])
def test_reads_need_a_session_and_the_view_permission(env, as_user, path):
    assert env["client"].get(path).status_code == 401
    as_user(perms=())
    assert env["client"].get(path).status_code == 403


def test_appeals_are_listed_with_string_ids(env, as_user):
    as_user()
    env["db"].on("FROM appeals", [{
        "id": 3, "user_id": 2, "username": "Jean", "ticket_channel_id": 77, "status": "open",
        "reason": "Je conteste", "opened_at": NOW, "decided_at": None, "decided_by": None,
    }])
    body = env["client"].get("/modsuite/appeals").json()
    assert body["appeals"][0]["user_id"] == "2" and body["appeals"][0]["ticket_channel_id"] == "77"
    assert body["appeals"][0]["reason"] == "Je conteste" and body["appeals"][0]["decided_at"] is None


def test_checks_are_listed_with_their_reasons(env, as_user):
    as_user()
    env["db"].on("FROM member_checks", [{
        "id": 8, "user_id": 5, "username": "Neuf", "reasons": ["compte créé aujourd'hui"], "status": "pending",
        "created_at": NOW, "decided_at": None, "decided_by": None,
    }])
    body = env["client"].get("/modsuite/checks").json()
    assert body["checks"][0]["reasons"] == ["compte créé aujourd'hui"] and body["checks"][0]["user_id"] == "5"


def test_status_filter_is_validated(env, as_user):
    as_user()
    assert env["client"].get("/modsuite/appeals?status=n-importe-quoi").status_code == 422


def test_report_is_relayed_from_the_bot(env, as_user):
    as_user()
    assert env["client"].get("/modsuite/report").json()["infractions"] == {"spam": 2}
    env["bot_down"] = True
    assert env["client"].get("/modsuite/report").status_code == 502


@pytest.mark.parametrize("path", [
    "/modsuite/appeals/3/accept", "/modsuite/appeals/3/reject",
    "/modsuite/checks/8/approve", "/modsuite/checks/8/kick",
])
def test_decisions_need_the_act_permission(env, as_user, path):
    as_user(perms=("moderation.view",))
    assert env["client"].post(path).status_code == 403
    assert env["posts"] == []


def test_decision_is_relayed_to_the_bot_with_the_actor_name(env, as_user):
    as_user()
    env["db"].on("user_voice_data", {"name": "Alice"})
    assert env["client"].post("/modsuite/appeals/3/accept").json() == {"ok": True}
    path, body = env["posts"][0]
    assert path == "/moderation/appeals/3/accept" and body == {"actor_name": "Alice"}
    env["client"].post("/modsuite/checks/8/kick")
    assert env["posts"][1][0] == "/moderation/checks/8/kick"


def test_decision_with_bot_down_is_502(env, as_user):
    as_user()
    env["bot_down"] = True
    assert env["client"].post("/modsuite/checks/8/approve").status_code == 502


def test_unknown_action_is_rejected(env, as_user):
    as_user()
    assert env["client"].post("/modsuite/checks/8/ban").status_code == 422


def _audit(env):
    import json
    return [{"action": a[1], "success": a[9], "details": json.loads(a[7])}
            for m, sql, a in env["db"].calls if m == "execute" and "INSERT INTO audit_events" in sql]


@pytest.mark.parametrize("path,action", [
    ("/modsuite/appeals/3/accept", "appeal_accept"), ("/modsuite/checks/8/kick", "member_check_kick"),
])
def test_bot_ok_false_is_journaled_as_failure(env, as_user, monkeypatch, path, action):
    as_user()

    async def refuse(p, json=None, timeout=1.5):
        return {"ok": False, "outcome": "already"}

    monkeypatch.setattr(modsuite.bot_client, "bot_post", refuse)
    r = env["client"].post(path)
    assert r.status_code == 200 and r.json()["ok"] is False
    rows = _audit(env)
    assert len(rows) == 1 and rows[0]["action"] == action and rows[0]["success"] is False
    assert rows[0]["details"]["error"] == "already"
