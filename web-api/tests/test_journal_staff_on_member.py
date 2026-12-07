"""Lot 4d : le staff agit sur un bien de membre -> une ligne ; le propriétaire sur le sien -> aucune."""
import json

import pytest

import bot_client
from limiter import limiter
from middleware import auth_middleware

SECRET = "texte-secret-du-ticket-xyz"


def login(client, monkeypatch, user_id, perms=(), is_admin=False):
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def fake_session(token):
        return {"sub": str(user_id), "is_admin": is_admin, "is_redacteur": False, "permissions": frozenset(perms)}

    monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
    client.cookies.set("better-auth.session_token", "tok")


def bot_ok(monkeypatch, answer):
    async def fake_post(path, json=None, timeout=1.5):
        return answer

    monkeypatch.setattr(bot_client, "bot_post", fake_post)


def audit(fake_db):
    rows = []
    for method, sql, args in fake_db.calls:
        if method == "execute" and "INSERT INTO audit_events" in sql:
            rows.append({"kind": args[0], "action": args[1], "actor_id": args[3], "target_id": args[5],
                         "details": json.loads(args[7]), "success": args[9], "args": args})
    return rows


@pytest.mark.parametrize("actor,logged", [(5, True), (7, False)])
def test_event_update(client, fake_db, monkeypatch, actor, logged):
    login(client, monkeypatch, actor, ("events.manage",))
    bot_ok(monkeypatch, {"status": "ok", "id": 3})
    fake_db.on("from community_events", 7)
    assert client.patch("/community-events/3", json={"title": "Autre"}).status_code == 200
    rows = audit(fake_db)
    if not logged:
        assert rows == []
        return
    assert len(rows) == 1
    r = rows[0]
    assert (r["action"], r["kind"], r["actor_id"], r["target_id"], r["success"]) == (
        "community_event_update", "content", 5, 7, True)
    assert r["details"] == {"champs": ["title"]}


@pytest.mark.parametrize("actor,logged", [(5, True), (7, False)])
def test_event_cancel(client, fake_db, monkeypatch, actor, logged):
    login(client, monkeypatch, actor, ("events.manage",))
    bot_ok(monkeypatch, {"status": "ok", "id": 3})
    fake_db.on("from community_events", 7)
    assert client.post("/community-events/3/cancel").status_code == 200
    rows = audit(fake_db)
    assert len(rows) == (1 if logged else 0)
    if logged:
        assert rows[0]["action"] == "community_event_cancel" and rows[0]["target_id"] == 7


def test_event_cancel_refused_logs_failure(client, fake_db, monkeypatch):
    login(client, monkeypatch, 5, ("events.manage",))
    bot_ok(monkeypatch, {"status": "forbidden", "error": "non"})
    fake_db.on("from community_events", 7)
    assert client.post("/community-events/3/cancel").status_code >= 400
    rows = audit(fake_db)
    assert len(rows) == 1 and rows[0]["success"] is False and "error" in rows[0]["details"]


def ticket_row(owner):
    return {"user_id": owner, "channel_id": 11, "status": "open", "ticket_number": 1, "subject": "s",
            "last_author_is_owner": True, "last_staff_message_id": None, "owner_read_message_id": None}


@pytest.mark.parametrize("actor,logged", [(5, True), (7, False)])
def test_ticket_text_reply(client, fake_db, monkeypatch, actor, logged):
    login(client, monkeypatch, actor, ("tickets.manage",))
    bot_ok(monkeypatch, {"id": "1"})
    fake_db.on("from tickets where id", ticket_row(7))
    assert client.post("/tickets/4/messages", json={"content": SECRET}).status_code == 200
    rows = audit(fake_db)
    assert len(rows) == (1 if logged else 0)
    if logged:
        r = rows[0]
        assert (r["action"], r["kind"], r["actor_id"], r["target_id"]) == ("ticket_staff_reply", "content", 5, 7)
        assert r["details"] == {"longueur": len(SECRET)}
        assert SECRET not in repr(r["args"])


@pytest.mark.parametrize("actor,logged", [(5, True), (7, False)])
def test_ticket_image_reply(client, fake_db, monkeypatch, actor, logged):
    login(client, monkeypatch, actor, ("tickets.manage",))
    bot_ok(monkeypatch, {"id": "1"})
    fake_db.on("from tickets where id", ticket_row(7))
    png = bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A]) + b"0" * 20
    r = client.post("/tickets/4/messages/image", files={"file": ("a.png", png, "image/png")},
                    data={"content": SECRET})
    assert r.status_code == 200, r.text
    rows = audit(fake_db)
    assert len(rows) == (1 if logged else 0)
    if logged:
        assert rows[0]["details"] == {"image": True}
        assert SECRET not in repr(rows[0]["args"])


@pytest.mark.parametrize("actor,admin,logged", [(5, True, True), (7, False, False), (7, True, False)])
def test_comment_delete(client, fake_db, monkeypatch, actor, admin, logged):
    login(client, monkeypatch, actor, (), is_admin=admin)
    fake_db.on("from article_comments", {"user_id": 7, "article_id": 12, "content": SECRET})
    assert client.delete("/comments/8").status_code == 204
    rows = audit(fake_db)
    assert len(rows) == (1 if logged else 0)
    if logged:
        r = rows[0]
        assert (r["action"], r["kind"], r["actor_id"], r["target_id"]) == ("comment_delete", "content", 5, 7)
        # Choix du propriétaire : le texte supprimé reste lisible dans le journal.
        assert r["details"] == {"article": 12, "texte": SECRET}


def test_ticket_reply_bot_failure_logs_failure_without_text(client, fake_db, monkeypatch):
    login(client, monkeypatch, 5, ("tickets.manage",))
    bot_ok(monkeypatch, None)
    fake_db.on("from tickets where id", ticket_row(7))
    assert client.post("/tickets/4/messages", json={"content": SECRET}).status_code == 502
    rows = audit(fake_db)
    assert len(rows) == 1 and rows[0]["action"] == "ticket_staff_reply" and rows[0]["success"] is False
    assert rows[0]["details"]["error"] and SECRET not in repr(rows[0]["args"])


def test_ticket_reply_bot_failure_by_owner_logs_nothing(client, fake_db, monkeypatch):
    login(client, monkeypatch, 7, ("tickets.manage",))
    bot_ok(monkeypatch, None)
    fake_db.on("from tickets where id", ticket_row(7))
    assert client.post("/tickets/4/messages", json={"content": SECRET}).status_code == 502
    assert audit(fake_db) == []


def test_event_organizer_lookup_failure_never_blocks_staff(client, fake_db, monkeypatch):
    login(client, monkeypatch, 5, ("events.manage",))
    bot_ok(monkeypatch, {"status": "ok", "id": 3})

    def boom(sql, *args):
        raise RuntimeError("base indisponible")

    fake_db.on("select organizer_id from community_events", boom)
    assert client.post("/community-events/3/cancel").status_code == 200
    assert audit(fake_db) == []


@pytest.mark.parametrize("actor,logged", [(5, True), (100, False)])
def test_lfg_cancel(client, fake_db, monkeypatch, actor, logged):
    login(client, monkeypatch, actor, ("games.manage",))
    fake_db.on("select user_id from lfg_posts", {"user_id": 100})
    assert client.delete("/lfg/7").status_code == 200
    rows = audit(fake_db)
    if not logged:
        assert rows == []
        return
    assert len(rows) == 1
    assert rows[0]["action"] == "lfg_cancel" and rows[0]["kind"] == "content"
    assert rows[0]["target_id"] == 100 and rows[0]["details"] == {"annonce": 7}


@pytest.mark.parametrize("actor,logged", [(5, True), (7, False)])
def test_ticket_close(client, fake_db, monkeypatch, actor, logged):
    login(client, monkeypatch, actor, ("tickets.manage",))
    bot_ok(monkeypatch, {"status": "closed"})
    fake_db.on("from tickets where id", ticket_row(7))
    assert client.post("/tickets/4/close").status_code == 200
    rows = audit(fake_db)
    assert len(rows) == (1 if logged else 0)
    if logged:
        r = rows[0]
        assert (r["action"], r["kind"], r["actor_id"], r["target_id"]) == ("ticket_staff_close", "content", 5, 7)
        assert r["details"] == {"ticket": 1}


def test_ticket_close_failure_logs_failure(client, fake_db, monkeypatch):
    login(client, monkeypatch, 5, ("tickets.manage",))
    bot_ok(monkeypatch, None)
    fake_db.on("from tickets where id", ticket_row(7))
    assert client.post("/tickets/4/close").status_code == 502
    rows = audit(fake_db)
    assert len(rows) == 1 and rows[0]["action"] == "ticket_staff_close" and rows[0]["success"] is False
