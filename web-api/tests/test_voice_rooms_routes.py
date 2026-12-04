"""Salons loués : le site lit la base et relaie au bot."""
from datetime import datetime, timezone

import pytest

import bot_client
from middleware import auth_middleware

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
ADMIN_CALLS = [
    ("get", "/voice-rooms/admin", None), ("get", "/voice-rooms/admin/7/messages", None),
    ("put", "/voice-rooms/admin/config", {"category_id": "5", "max_active": 10}),
    ("post", "/voice-rooms/admin/7/end", None), ("put", "/voice-rooms/admin/bans/5", None),
    ("delete", "/voice-rooms/admin/bans/5", None),
]


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(sub=100, *perms):
        async def fake_session(token):
            return {"sub": str(sub), "is_admin": False, "is_redacteur": False, "permissions": frozenset(perms)}

        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


@pytest.fixture
def bot(monkeypatch):
    calls, answer = [], {"status": "renewed", "balance": 1}

    async def post(path, json=None, timeout=5):
        calls.append((path, json))
        return answer or None

    monkeypatch.setattr(bot_client, "bot_post", post)
    return calls, answer


@pytest.mark.parametrize("method,url,body", ADMIN_CALLS + [("get", "/voice-rooms/mine", None)])
def test_without_session_is_401(client, fake_db, method, url, body):
    assert client.request(method, url, json=body).status_code == 401


@pytest.mark.parametrize("method,url,body", ADMIN_CALLS)
def test_admin_routes_need_a_permission(client, fake_db, as_user, method, url, body):
    as_user(100)
    assert client.request(method, url, json=body).status_code == 403


def test_renew_uses_the_session_identity(client, fake_db, as_user, bot):
    as_user(100)
    assert client.post("/voice-rooms/renew", json={"user_id": 999}).status_code == 200
    assert bot[0] == [("/voice-rooms/renew", {"user_id": 100})]


@pytest.mark.parametrize("status,code", [("too_far", 409), ("banned", 403), ("funds", 409), ("not_found", 404)])
def test_bot_refusals_are_translated(client, fake_db, as_user, bot, status, code):
    as_user(100)
    bot[1]["status"] = status
    assert client.post("/voice-rooms/renew").status_code == code


def test_unreachable_bot_is_502(client, fake_db, as_user, bot):
    as_user(100)
    bot[1].clear()
    assert client.post("/voice-rooms/abandon").status_code == 502


def test_mine_without_rental(client, fake_db, as_user):
    as_user(100)
    assert client.get("/voice-rooms/mine").json() == {"rental": None}


def test_messages_are_private_json(client, fake_db, as_user):
    as_user(100, "settings.manage", "moderation.view")
    fake_db.on("from voice_rental_messages", [{
        "message_id": 55, "author_id": 5, "author_name": "bob", "original_content": "a", "content": "b",
        "attachments": '[{"name": "x", "url": "https://x"}]', "created_at": NOW, "edited_at": NOW,
        "deleted_at": None}])
    r = client.get("/voice-rooms/admin/7/messages")
    assert r.headers["cache-control"] == "private, no-store"
    message = r.json()["messages"][0]
    assert message["author_id"] == "5" and message["attachments"][0]["name"] == "x"


def test_settings_manager_reads_the_config_but_not_the_logs(client, fake_db, as_user):
    as_user(100, "settings.manage")
    assert client.get("/voice-rooms/admin").status_code == 200
    assert client.get("/voice-rooms/admin/7/messages").status_code == 403


def test_older_messages_are_reachable(client, fake_db, as_user):
    as_user(100, "moderation.view")
    assert client.get("/voice-rooms/admin/7/messages?before=900").json() == {"messages": [], "more": False}
    sql, args = fake_db.calls[-1][1], fake_db.calls[-1][2]
    assert "desc" in sql.lower() and args == (7, 900)
