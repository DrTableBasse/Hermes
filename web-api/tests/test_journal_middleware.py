import pytest

import journal
from tests.conftest import FakeDB  # noqa: F401  (le fixture fake_db vient de conftest)


@pytest.fixture(autouse=True)
def _clean():
    journal.reset()
    yield
    journal.reset()


def _rows():
    return journal.pending()


def test_get_logged_without_body(client, fake_db):
    client.get("/leaderboard/global?token=abc&page=2", headers={
        "x-client-ip": "1.2.3.4", "user-agent": "U" * 400})
    (row,) = _rows()
    assert row["method"] == "GET" and row["path"] == "/leaderboard/global"
    assert row["body"] is None and row["ip"] == "1.2.3.4"
    assert row["query"] == "token=***&page=2"
    assert len(row["user_agent"]) == 255
    assert isinstance(row["status"], int) and row["duration_ms"] >= 0


def test_health_not_logged(client):
    assert client.get("/health").status_code == 200
    assert _rows() == []


def test_gestion_body_masked(client, fake_db, admin_session, monkeypatch):
    import bot_client

    async def post(path, json=None, timeout=None):
        return {"status": "ok"}

    monkeypatch.setattr(bot_client, "bot_post", post)
    r = admin_session.put("/admin/integrations/twitch", json={"client_id": "abc", "client_secret": "s3"})
    assert r.status_code == 200
    (row,) = _rows()
    assert row["route"] == "/admin/integrations/twitch"
    assert row["body"] == {"client_id": "abc", "client_secret": "***"}
    assert row["user_id"] == 1


def test_member_route_no_body(client, fake_db, member_session):
    fake_db.on("birthday_set", {"status": "ok"})
    r = member_session.put("/birthday/me", json={"day": 3, "month": 4})
    assert r.status_code == 200
    (row,) = _rows()
    assert row["route"] == "/birthday/me" and row["body"] is None and row["user_id"] == 1


def test_route_template_for_parametrised_route(client, fake_db, admin_session):
    admin_session.delete("/admin/quest-templates/7")
    (row,) = _rows()
    assert row["path"] == "/admin/quest-templates/7"
    assert row["route"] == "/admin/quest-templates/{template_id}"


def test_unhandled_error_logged_500(client):
    from main import app

    async def boom():
        raise RuntimeError("boom")

    app.add_api_route("/__boom", boom, methods=["GET"])
    try:
        with pytest.raises(RuntimeError):
            client.get("/__boom")
    finally:
        app.router.routes = [r for r in app.router.routes if getattr(r, "path", None) != "/__boom"]
    (row,) = _rows()
    assert row["path"] == "/__boom" and row["status"] == 500


def test_streaming_csv_intact(client, fake_db, admin_session):
    from datetime import datetime, timezone
    fake_db.on("from audit_events", [])
    r = admin_session.get("/admin/audit.csv")
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    assert "Content-Disposition" in r.headers or "content-disposition" in r.headers
    (row,) = _rows()
    assert row["status"] == 200 and row["route"] == "/admin/audit.csv" and row["body"] is None


def test_streaming_response_not_buffered(client):
    from main import app
    from fastapi.responses import StreamingResponse

    async def gen():
        for i in range(3):
            yield f"part{i};"

    async def stream():
        return StreamingResponse(gen(), media_type="text/plain")

    app.add_api_route("/__stream", stream, methods=["GET"])
    try:
        r = client.get("/__stream")
    finally:
        app.router.routes = [r_ for r_ in app.router.routes if getattr(r_, "path", None) != "/__stream"]
    assert r.text == "part0;part1;part2;"
    assert _rows()[0]["status"] == 200


def test_identity_recorded(client, fake_db, member_session):
    fake_db.on("birthday", {"day": 1})
    member_session.get("/notifications")
    assert _rows()[-1]["user_id"] == 1


def test_anonymous_has_no_user(client, fake_db):
    client.get("/leaderboard/global")
    assert _rows()[0]["user_id"] is None


def test_request_id_shared_with_log(client, fake_db, admin_session):
    admin_session.delete("/admin/quest-templates/7")
    (row,) = _rows()
    inserts = [c for c in fake_db.calls if "INSERT INTO audit_events" in c[1]]
    assert len(inserts) == 1
    assert inserts[0][2][8] == row["id"]
