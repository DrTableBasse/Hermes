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
    ("get", "/community-events/admin", None), ("put", "/community-events/admin/config", {"max_minutes": 60}),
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


def test_update_sends_only_given_fields(session_with, fake_db, bot):
    client = session_with({"events.manage"})
    assert client.patch("/community-events/3", json={"capacity": None, "title": "Neuf"}).status_code == 200
    assert bot[0] == [("/community-events/3/update", {"title": "Neuf", "capacity": None, "actor_id": 1})]


@pytest.mark.parametrize("status, code", [("invalid", 422), ("not_configured", 409), ("failed", 502)])
def test_write_refusals_keep_the_bot_message(session_with, bot, status, code):
    bot[1]["value"] = {"status": status, "error": "Message clair"}
    r = session_with({"events.manage"}).post("/community-events", json=EVENT)
    assert r.status_code == code and r.json()["detail"] == "Message clair"


def last_config_update(fake_db):
    return [c[2] for c in fake_db.calls if "UPDATE community_event_config" in c[1]][-1]


def test_config_is_a_setting(session_with, fake_db, bot):
    body = {"announce_channel_id": "20", "category_id": None, "max_minutes": 180}
    assert session_with({"events.manage"}).put("/community-events/admin/config", json=body).status_code == 403
    client = session_with({"settings.manage"})
    assert client.put("/community-events/admin/config", json=body).status_code == 200
    assert last_config_update(fake_db) == (20, None, 180, True, 3, 1, 3)
    limits = {**body, "member_creation": False, "member_weekly_max": 2, "member_day_max": 2, "day_max": 0}
    assert client.put("/community-events/admin/config", json=limits).status_code == 200
    assert last_config_update(fake_db) == (20, None, 180, False, 2, 2, 0)
    assert client.put("/community-events/admin/config", json={**body, "day_max": -1}).status_code == 422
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


# ── Création par les membres ─────────────────────────────────────────────────

def test_member_creates_with_session_identity(member_session, bot):
    r = member_session.post("/community-events", json={**EVENT, "actor_id": 99})
    assert r.status_code == 200 and r.json() == {"id": 3}
    assert bot[0][0][1]["actor_id"] == 1  # jamais celui du corps


def test_anonymous_cannot_create(client, bot):
    assert client.post("/community-events", json=EVENT).status_code == 401 and bot[0] == []


@pytest.mark.parametrize("status, code", [("quota", 409), ("forbidden", 403)])
def test_member_refusals_keep_the_bot_message(member_session, bot, status, code):
    bot[1]["value"] = {"status": status, "error": "Tu as déjà un événement ce jour-là."}
    r = member_session.post("/community-events", json=EVENT)
    assert r.status_code == code and r.json()["detail"] == "Tu as déjà un événement ce jour-là."


def test_organizer_updates_and_cancels_own_event(member_session, fake_db, bot):
    fake_db.on("SELECT organizer_id", {"organizer_id": 1})
    assert member_session.patch("/community-events/3", json={"title": "Neuf"}).status_code == 200
    assert member_session.post("/community-events/3/cancel").status_code == 200
    assert bot[0] == [("/community-events/3/update", {"title": "Neuf", "actor_id": 1}),
                      ("/community-events/3/cancel", {"actor_id": 1})]


def test_member_cannot_touch_someone_elses_event(member_session, fake_db, bot):
    organizer = {"value": {"organizer_id": 9}}
    fake_db.on("SELECT organizer_id", lambda *_: organizer["value"])
    assert member_session.patch("/community-events/3", json={"title": "x"}).status_code == 403
    assert member_session.post("/community-events/3/cancel").status_code == 403
    organizer["value"] = None
    assert member_session.post("/community-events/3/cancel").status_code == 404
    assert bot[0] == []


def test_staff_touches_any_event_even_unknown_to_the_site(session_with, fake_db, bot):
    client = session_with({"events.manage"})
    assert client.post("/community-events/3/cancel").status_code == 200
    # La lecture de l'organisateur sert au journal seulement : aucun refus côté site pour le staff.
    assert bot[0] == [("/community-events/3/cancel", {"actor_id": 1})]


def test_detail_tells_the_organizer_they_can_edit(member_session, fake_db):
    row = {"value": {**ROW, "organizer_id": 1}}
    fake_db.on("WHERE e.id", lambda *_: row["value"])
    body = member_session.get("/community-events/3").json()
    assert body["is_mine"] is True and body["can_edit"] is True and body["can_manage"] is False
    row["value"] = dict(ROW)
    assert member_session.get("/community-events/3").json()["can_edit"] is False


def test_options_for_members(member_session, fake_db):
    config = {"max_minutes": 120, "member_creation": True, "member_weekly_max": 3, "member_day_max": 1,
              "day_max": 3}
    fake_db.on("FROM community_event_config", lambda *_: config)
    fake_db.on("FROM site_games", [{"key": "dbd", "name": "Dead by Daylight"}])
    body = member_session.get("/community-events/options").json()
    assert body == {"max_minutes": 120, "can_create": True, "games": [{"key": "dbd", "name": "Dead by Daylight"}]}
    config["member_creation"] = False
    assert member_session.get("/community-events/options").json()["can_create"] is False


def test_options_need_a_session(client):
    assert client.get("/community-events/options").status_code == 401


def test_announce_channel_creation_is_a_setting_and_relays_to_the_bot(session_with, bot):
    bot[1]["value"] = {"status": "ok", "id": "99", "name": "annonces-animations"}
    assert session_with({"events.manage"}).post("/community-events/admin/announce-channel").status_code == 403
    r = session_with({"settings.manage"}).post("/community-events/admin/announce-channel")
    assert r.status_code == 200 and r.json() == {"id": "99", "name": "annonces-animations"}
    assert bot[0] == [("/community-events/announce-channel", {})]


def test_announce_channel_refusal_keeps_the_bot_message(session_with, bot):
    bot[1]["value"] = {"status": "invalid", "error": "Catégorie introuvable sur le serveur."}
    r = session_with({"settings.manage"}).post("/community-events/admin/announce-channel")
    assert r.status_code == 422 and "Catégorie" in r.json()["detail"]


def test_transcript_needs_the_right_and_decodes_json(session_with, fake_db):
    row = {"title": "Soirée", "transcript": json.dumps([{"at": "x", "author_id": "1", "author": "A", "bot": False,
                                                          "content": "Salut", "attachments": []}]),
           "transcript_at": START, "thread_id": None}
    fake_db.on("transcript", row)
    assert session_with(set()).get("/community-events/3/transcript").status_code == 403
    body = session_with({"events.manage"}).get("/community-events/3/transcript").json()
    assert body["available"] and body["entries"][0]["content"] == "Salut" and body["thread_open"] is False
