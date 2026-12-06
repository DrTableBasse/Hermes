"""Événements : lecture de la base, droits, identité de session et relais au bot."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import bot_client

START = datetime(2026, 12, 10, 20, tzinfo=timezone.utc)
ROW = {
    "id": 3, "guild_id": 1, "title": "Soirée", "description": "", "game_key": None, "game_name": None,
    "starts_at": START, "ends_at": START + timedelta(hours=2), "capacity": 5, "organizer_id": 9,
    "organizer_name": "Chef", "status": "scheduled", "voice_channel_id": 123456789012345678, "report": None,
    "yes_count": 1, "maybe_count": 0, "my_answer": None,
}
EVENT = {"title": "Soirée", "starts_at": "2026-12-10T21:00", "minutes": 120}


@pytest.fixture(autouse=True)
def _fresh():
    from limiter import limiter
    limiter.reset()


@pytest.fixture
def bot(monkeypatch):
    calls = []
    answer = {"value": {"status": "ok", "id": 3}}

    async def post(path, json=None, timeout=0):
        calls.append((path, json))
        return answer["value"]

    monkeypatch.setattr(bot_client, "bot_post", post)
    return calls, answer


def test_anonymous_reads_without_names_and_cannot_sign_up(client, fake_db, bot):
    fake_db.on("FROM community_events", dict(ROW))
    body = client.get("/community-events/3").json()
    assert body["signups"] == [] and body["can_manage"] is False and body["my_answer"] is None
    assert body["voice_url"] is None
    assert not any("community_event_signups s LEFT JOIN" in sql for _, sql, _ in fake_db.calls)
    assert client.put("/community-events/3/signup", json={"answer": "yes"}).status_code == 401
    assert bot[0] == []


def test_member_gets_the_voice_link(member_session, fake_db):
    fake_db.on("WHERE e.id", dict(ROW))
    body = member_session.get("/community-events/3").json()
    assert body["voice_url"] == "https://discord.com/channels/1/123456789012345678"


def test_list(client, fake_db):
    fake_db.on("e.status = 'scheduled' AND", [dict(ROW)])
    body = client.get("/community-events").json()
    assert [e["id"] for e in body["upcoming"]] == [3] and body["past"] == []


def test_unknown_event(client, fake_db):
    assert client.get("/community-events/99").status_code == 404


def test_report_with_names(member_session, fake_db):
    report = {"attended": [10, 11], "yes_total": 3, "yes_attended": 1, "peak": 2, "duration_seconds": 3600}
    fake_db.on("WHERE e.id", {**ROW, "status": "done", "report": json.dumps(report)})
    fake_db.on("community_event_signups s LEFT JOIN", [{"answer": "yes", "name": "Ana"}])
    fake_db.on("WHERE user_id = ANY", [{"user_id": 10, "name": "Ana"}])
    body = member_session.get("/community-events/3").json()
    assert body["report"]["attendees"] == ["Ana", "Membre"] and body["report"]["attended_count"] == 2
    assert body["signups"] == [{"answer": "yes", "name": "Ana"}] and body["voice_url"] is None
    assert fake_db.calls[0][2] == (1, 3)  # ma réponse : identité de la session


def test_signup_uses_session_identity(member_session, bot):
    calls, _ = bot
    r = member_session.put("/community-events/3/signup", json={"answer": "maybe", "user_id": 99})
    assert r.status_code == 200
    assert calls == [("/community-events/3/signup", {"user_id": 1, "answer": "maybe"})]


@pytest.mark.parametrize("status, code", [("full", 409), ("started", 409), ("cancelled", 409),
                                          ("not_found", 404), ("not_member", 403), ("weird", 502)])
def test_signup_refusals(member_session, bot, status, code):
    bot[1]["value"] = {"status": status}
    assert member_session.put("/community-events/3/signup", json={"answer": "yes"}).status_code == code


def test_bot_unreachable(member_session, bot):
    bot[1]["value"] = None
    assert member_session.put("/community-events/3/signup", json={"answer": "yes"}).status_code == 502


def test_signup_rate_limited(member_session, bot):
    codes = [member_session.put("/community-events/3/signup", json={"answer": "no"}).status_code
             for _ in range(11)]
    assert codes == [200] * 10 + [429]


@pytest.mark.parametrize("method, path, body", [
    ("post", "/community-events", EVENT), ("patch", "/community-events/3", {"title": "x"}),
    ("post", "/community-events/3/cancel", None), ("get", "/community-events/admin", None),
    ("put", "/community-events/admin/config", {"max_minutes": 60}),
])
def test_management_needs_a_right(member_session, bot, method, path, body):
    kwargs = {"json": body} if body is not None else {}
    assert getattr(member_session, method)(path, **kwargs).status_code == 403
    assert bot[0] == []


def test_create_reads_paris_time(session_with, bot):
    client = session_with({"events.manage"})
    assert client.post("/community-events", json=EVENT).json() == {"id": 3}
    path, payload = bot[0][0]
    assert path == "/community-events" and payload["starts_at"] == "2026-12-10T21:00:00+01:00"
    assert payload["actor_id"] == 1 and payload["capacity"] is None


def test_update_sends_only_given_fields(session_with, bot):
    client = session_with({"events.manage"})
    assert client.patch("/community-events/3", json={"capacity": None, "title": "Neuf"}).status_code == 200
    assert bot[0] == [("/community-events/3/update", {"title": "Neuf", "capacity": None})]


@pytest.mark.parametrize("status, code", [("invalid", 422), ("not_configured", 409), ("failed", 502)])
def test_write_refusals_keep_the_bot_message(session_with, bot, status, code):
    bot[1]["value"] = {"status": status, "error": "Message clair"}
    r = session_with({"events.manage"}).post("/community-events", json=EVENT)
    assert r.status_code == code and r.json()["detail"] == "Message clair"


def test_config_is_a_setting(session_with, fake_db, bot):
    body = {"announce_channel_id": "20", "category_id": None, "max_minutes": 180}
    assert session_with({"events.manage"}).put("/community-events/admin/config", json=body).status_code == 403
    client = session_with({"settings.manage"})
    assert client.put("/community-events/admin/config", json=body).status_code == 200
    assert fake_db.calls[-1][2] == (20, None, 180)
    assert client.put("/community-events/admin/config", json={**body, "max_minutes": 241}).status_code == 422


def test_admin_overview(session_with, fake_db):
    fake_db.on("community_event_config", {"announce_channel_id": 123456789012345678, "category_id": None,
                                          "max_minutes": 240})
    fake_db.on("FROM site_games", [{"key": "dbd", "name": "Dead by Daylight"}])
    body = session_with({"events.manage"}).get("/community-events/admin").json()
    assert body["config"]["announce_channel_id"] == "123456789012345678"
    assert body["games"] == [{"key": "dbd", "name": "Dead by Daylight"}]


def test_bell_push_links_to_the_event(monkeypatch, fake_db):
    import asyncio

    import push_jobs
    sent = []

    async def send(user_id, payload):
        sent.append(payload["url"])
        return 1

    monkeypatch.setattr(push_jobs, "send_to_user", send)
    fake_db.on("FROM push_state", 1)
    fake_db.on("FROM user_notifications n", [
        {"id": 2, "user_id": 5, "title": "t", "description": "d", "type": "community_event", "related_id": 3}])
    asyncio.run(push_jobs.poll_bell_once())
    assert sent == ["/evenements/3"]
