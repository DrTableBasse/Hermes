"""Routes web de la discussion d'un ticket : lecture, envoi, droits."""
import pytest

from limiter import limiter
from middleware import auth_middleware
from routes import tickets

TICKET = {"user_id": 9, "channel_id": 55, "status": "open", "ticket_number": 23, "subject": "Support — Test",
          "last_author_is_owner": False, "last_staff_message_id": 200, "owner_read_message_id": None}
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
    assert body["ticket"] == {"id": 3, "ticket_number": 23, "subject": "Support — Test", "status": "open",
                              "awaiting": "member"}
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


# ── Indicateurs : en attente, nouvelle réponse ───────────────────────────────

def test_opening_the_conversation_marks_the_staff_replies_as_read_for_the_owner(env, as_user):
    as_user(sub="9")
    env["client"].get("/tickets/3/messages")
    upd = [c for c in env["db"].calls if "UPDATE tickets SET owner_read_message_id" in c[1]]
    assert len(upd) == 1 and upd[0][2][0] == 3
    notif = [c for c in env["db"].calls if "UPDATE user_notifications SET read = TRUE" in c[1]]
    assert notif and notif[0][2] == (9, 3)


def test_the_staff_viewing_a_ticket_does_not_mark_it_read(env, as_user):
    as_user(perms=("tickets.manage",), sub="4")
    env["client"].get("/tickets/3/messages")
    assert not any("owner_read_message_id" in c[1] and "UPDATE" in c[1] for c in env["db"].calls)


@pytest.mark.parametrize("last_owner,status,expected", [
    (True, "open", "staff"), (None, "open", "staff"), (False, "open", "member"),
    (True, "closed", None), (False, "closed", None),
])
def test_awaiting_says_who_must_answer(env, as_user, last_owner, status, expected):
    as_user(sub="9")
    env["db"].rules.clear()
    env["db"].on("FROM tickets WHERE id", {**TICKET, "last_author_is_owner": last_owner, "status": status})
    assert env["client"].get("/tickets/3/messages").json()["ticket"]["awaiting"] == expected


def test_lists_carry_awaiting_and_unread(env, as_user):
    as_user(perms=("tickets.manage",), sub="9")
    base = {"id": 1, "ticket_number": 1, "user_id": 9, "username": "x", "subject": "s", "status": "open",
            "created_at": None, "closed_at": None, "has_transcript": False}
    env["db"].on("COUNT(*)", 3)
    env["db"].on("FROM tickets t", [
        {**base, "last_author_is_owner": True, "last_staff_message_id": None, "owner_read_message_id": None},
        {**base, "id": 2, "last_author_is_owner": False, "last_staff_message_id": 50, "owner_read_message_id": 40},
        {**base, "id": 3, "last_author_is_owner": False, "last_staff_message_id": 50, "owner_read_message_id": 50},
    ])
    rows = env["client"].get("/tickets").json()["tickets"]
    assert [(r["awaiting"], r["unread"]) for r in rows] == [("staff", False), ("member", True), ("member", False)]


# ── Image ────────────────────────────────────────────────────────────────────

PNG = bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A]) + b"0" * 30


def upload(env, data=PNG, name="a.png", content="", extra=None):
    files = {"file": (name, data, "image/png")} if data is not None else None
    return env["client"].post("/tickets/3/messages/image", files=files, data={"content": content, **(extra or {})})


def test_image_upload_requires_a_session(env):
    assert upload(env).status_code == 401


def test_an_image_is_relayed_to_the_bot_as_base64_under_the_session_identity(env, as_user):
    import base64
    as_user(sub="9")
    r = upload(env, content="Voici")
    assert r.status_code == 200 and r.json() == {"id": "7"}
    path, sent = env["posts"][0]
    assert path == "/tickets/channel/55/messages"
    assert base64.b64decode(sent["image_b64"]) == PNG and sent["content"] == "Voici" and sent["author_id"] == 9


def test_a_fake_image_is_refused_by_its_bytes(env, as_user):
    as_user(sub="9")
    assert upload(env, data=b"<svg onload=alert(1)>", name="x.png").status_code == 400
    assert upload(env, data=b"%PDF-1.4 hello", name="x.pdf").status_code == 400
    assert env["posts"] == []


def test_an_oversized_image_is_a_413(env, as_user):
    as_user(sub="9")
    assert upload(env, data=PNG + b"0" * (5 * 1024 * 1024)).status_code == 413
    assert env["posts"] == []


def test_a_missing_file_is_a_422(env, as_user):
    as_user(sub="9")
    assert env["client"].post("/tickets/3/messages/image", data={"content": "x"}).status_code == 422


def test_image_rights_and_closed_ticket(env, as_user):
    as_user(sub="4")
    assert upload(env).status_code == 403
    as_user(sub="9")
    env["db"].rules.clear()
    env["db"].on("FROM tickets WHERE id", {**TICKET, "status": "closed"})
    assert upload(env).status_code == 409
    assert env["posts"] == []


def test_an_overlong_caption_is_refused(env, as_user):
    as_user(sub="9")
    assert upload(env, content="x" * 1001).status_code == 422


def test_image_bot_outage_is_a_502(env, as_user):
    as_user(sub="9")
    env["bot_down"] = True
    assert upload(env).status_code == 502


# ── Fermeture ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sub,perms", [("9", ()), ("4", ("tickets.manage",))])
def test_the_owner_or_the_staff_closes(env, as_user, sub, perms):
    as_user(perms, sub=sub)
    env["post_result"] = {"status": "closed"}
    r = env["client"].post("/tickets/3/close")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert env["posts"] == [("/tickets/channel/55/close", {"author_id": int(sub), "author_name": "Ricardo"})]


def test_another_member_cannot_close(env, as_user):
    as_user(sub="4")
    assert env["client"].post("/tickets/3/close").status_code == 403
    assert env["posts"] == []


def test_a_closed_ticket_cannot_be_closed_again(env, as_user):
    as_user(sub="9")
    env["db"].rules.clear()
    env["db"].on("FROM tickets WHERE id", {**TICKET, "status": "closed"})
    assert env["client"].post("/tickets/3/close").status_code == 409
    assert env["posts"] == []


@pytest.mark.parametrize("result,code,words", [
    ({"status": "not_open"}, 409, "en cours de fermeture"),
    ({"status": "ad_pending"}, 409, "publicité"),
    (None, 502, "réessaie"),
])
def test_closing_refusals(env, as_user, result, code, words):
    as_user(sub="9")
    env["post_result"] = result
    r = env["client"].post("/tickets/3/close")
    assert r.status_code == code and words in r.json()["detail"]


def test_a_purged_closed_ticket_still_opens_without_messages(env, as_user):
    as_user(sub="9")
    env["bot_down"] = True
    env["db"].rules.clear()
    env["db"].on("FROM tickets WHERE id", {**TICKET, "status": "closed"})
    body = env["client"].get("/tickets/3/messages").json()
    assert body["messages"] == [] and body["ticket"]["status"] == "closed"
