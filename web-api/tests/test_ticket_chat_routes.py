"""Routes web de la discussion d'un ticket : lecture, envoi, droits."""
import pytest

from limiter import limiter
from middleware import auth_middleware
from routes import tickets

TICKET = {"user_id": 9, "channel_id": 55, "status": "open", "ticket_number": 23, "subject": "Support — Test"}
MSGS = {"status": "open", "messages": [
    {"id": "1", "author_id": "9", "author_name": "Moi", "avatar_url": None, "content": "a", "from_site": True,
     "created_at": "2026-12-03T12:00:00+00:00", "attachments": []},
    {"id": "2", "author_id": "5", "author_name": "Staff", "avatar_url": None, "content": "b", "from_site": False,
     "created_at": "2026-12-03T12:01:00+00:00", "attachments": []},
]}


@pytest.fixture
def env(client, fake_db, monkeypatch):
    st = {"gets": [], "posts": [], "bot_down": False, "post_result": {"status": "sent", "id": "7"}}
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def fake_get(path, timeout=1.5):
        st["gets"].append(path)
        return None if st["bot_down"] else MSGS

    async def fake_post(path, json=None, timeout=1.5):
        st["posts"].append((path, json))
        return None if st["bot_down"] else st["post_result"]

    monkeypatch.setattr(tickets.bot_client, "bot_get", fake_get)
    monkeypatch.setattr(tickets.bot_client, "bot_post", fake_post)
    fake_db.on("FROM tickets WHERE id", TICKET)
    fake_db.on("FROM user_voice_data", {"name": "Ricardo", "discord_avatar": "https://cdn/a.png"})
    st["client"], st["db"] = client, fake_db
    return st


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(perms=(), sub="9"):
        async def fake_session(token):
            return {"sub": sub, "is_admin": False, "is_redacteur": False, "permissions": frozenset(perms)}

        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


def test_a_session_is_required(env):
    assert env["client"].get("/tickets/3/messages").status_code == 401
    assert env["client"].post("/tickets/3/messages", json={"content": "x"}).status_code == 401


def test_the_owner_reads_the_conversation_with_ownership_flags(env, as_user):
    as_user(sub="9")
    body = env["client"].get("/tickets/3/messages").json()
    assert body["ticket"] == {"id": 3, "ticket_number": 23, "subject": "Support — Test", "status": "open"}
    assert [m["mine"] for m in body["messages"]] == [True, False]
    assert env["gets"] == ["/tickets/channel/55/messages"]


def test_after_cursor_is_forwarded_as_digits_only(env, as_user):
    as_user(sub="9")
    env["client"].get("/tickets/3/messages?after=123")
    assert env["gets"][-1] == "/tickets/channel/55/messages?after=123"
    assert env["client"].get("/tickets/3/messages?after=1;DROP").status_code == 422


def test_another_member_gets_403_even_for_an_unknown_ticket(env, as_user):
    as_user(sub="4")
    assert env["client"].get("/tickets/3/messages").status_code == 403
    env["db"].rules.clear()
    assert env["client"].get("/tickets/3/messages").status_code == 403
    assert env["gets"] == []


def test_the_staff_reads_any_ticket_and_404_when_missing(env, as_user):
    as_user(perms=("tickets.manage",), sub="4")
    assert env["client"].get("/tickets/3/messages").status_code == 200
    env["db"].rules.clear()
    assert env["client"].get("/tickets/3/messages").status_code == 404


def test_bot_down_is_a_502(env, as_user):
    as_user(sub="9")
    env["bot_down"] = True
    assert env["client"].get("/tickets/3/messages").status_code == 502


def test_send_posts_with_the_session_identity(env, as_user):
    as_user(sub="9")
    r = env["client"].post("/tickets/3/messages", json={"content": "Salut", "author_id": 1})
    assert r.status_code == 200 and r.json() == {"id": "7"}
    path, sent = env["posts"][0]
    assert path == "/tickets/channel/55/messages"
    assert sent == {"author_id": 9, "author_name": "Ricardo", "avatar_url": "https://cdn/a.png", "content": "Salut"}


def test_staff_can_answer_under_their_own_name(env, as_user):
    as_user(perms=("tickets.manage",), sub="4")
    assert env["client"].post("/tickets/3/messages", json={"content": "Bonjour"}).status_code == 200
    assert env["posts"][0][1]["author_id"] == 4


def test_a_stranger_cannot_write(env, as_user):
    as_user(sub="4")
    assert env["client"].post("/tickets/3/messages", json={"content": "x"}).status_code == 403
    assert env["posts"] == []


def test_a_closed_ticket_refuses_new_messages_without_calling_the_bot(env, as_user):
    as_user(sub="9")
    env["db"].rules.clear()
    env["db"].on("FROM tickets WHERE id", {**TICKET, "status": "closed"})
    assert env["client"].post("/tickets/3/messages", json={"content": "x"}).status_code == 409
    assert env["posts"] == []


@pytest.mark.parametrize("body", [{"content": ""}, {"content": "   "}, {"content": "x" * 1001}, {}])
def test_content_is_validated_before_anything_else(env, as_user, body):
    as_user(sub="9")
    assert env["client"].post("/tickets/3/messages", json=body).status_code == 422
    assert env["posts"] == []


def test_bot_refusals_and_outage_are_relayed(env, as_user):
    as_user(sub="9")
    env["post_result"] = {"status": "closed", "id": None}
    # le bot répond par un code HTTP ; bot_client renvoie None dans ce cas : 502
    env["bot_down"] = True
    assert env["client"].post("/tickets/3/messages", json={"content": "x"}).status_code == 502


def test_sending_is_rate_limited(env, as_user, monkeypatch):
    as_user(sub="9")
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    codes = [env["client"].post("/tickets/3/messages", json={"content": "x"}).status_code for _ in range(22)]
    assert codes[:20] == [200] * 20 and 429 in codes[20:]
