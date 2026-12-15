"""Streamers (droit streamers.manage) et clés (administrateurs) depuis le site : relais vers le bot, refus expliqués."""
import pytest

import bot_client
from routes import admin as admin_routes
from middleware import auth_middleware

ADMIN = {"discordId": "42", "isAdmin": True, "isRedacteur": False, "sitePermissions": []}
STAFF = {"discordId": "43", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["admin.view", "settings.manage"]}
STREAMERS = {"discordId": "44", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["streamers.manage"]}
ALERT = {"platform": "twitch", "channel": "zerator", "discord_channel_id": "1542735251468591144", "role_id": None}
UPDATE = {"discord_channel_id": "1542735251468591144", "role_id": None, "message": "Live !", "enabled": False}
ALERT_ROUTES = [
    ("get", "/admin/stream-alerts", None), ("post", "/admin/stream-alerts", ALERT),
    ("patch", "/admin/stream-alerts/3", UPDATE), ("delete", "/admin/stream-alerts/3", None),
]
KEY_ROUTES = [
    ("put", "/admin/integrations/twitch", {"client_id": "a", "client_secret": "b"}),
    ("delete", "/admin/integrations/twitch", None),
    ("put", "/admin/integrations/youtube", {"api_key": "k"}), ("delete", "/admin/integrations/youtube", None),
]
OVERVIEW = {"alerts": [], "twitch": {"configured": True, "client_id": "monid", "updated_at": None},
            "youtube": {"configured": False, "updated_at": None}}


def _login(client, fake_db, row):
    auth_middleware.clear_session_cache()  # la session change de droits : pas de cache de 30 s ici
    fake_db.on("from session", row)
    client.cookies.set("better-auth.session_token", "tok")


def _bot(monkeypatch, answer):
    sent = []

    async def post(path, json=None, timeout=1.5):
        sent.append((path, json))
        return answer

    async def get(path, timeout=1.5):
        sent.append((path, None))
        return answer

    monkeypatch.setattr(bot_client, "bot_post", post)
    monkeypatch.setattr(bot_client, "bot_get", get)
    return sent


@pytest.mark.parametrize("method, path, body", ALERT_ROUTES + KEY_ROUTES)
def test_settings_right_is_not_enough(client, fake_db, monkeypatch, method, path, body):
    _login(client, fake_db, STAFF)
    sent = _bot(monkeypatch, {"status": "ok"})
    r = client.request(method.upper(), path, json=body)
    assert r.status_code == 403 and sent == []


@pytest.mark.parametrize("method, path, body", KEY_ROUTES)
def test_keys_stay_for_administrators(client, fake_db, monkeypatch, method, path, body):
    _login(client, fake_db, STREAMERS)
    sent = _bot(monkeypatch, {"status": "ok"})
    assert client.request(method.upper(), path, json=body).status_code == 403 and sent == []


def test_streamers_right_reads_the_list_without_the_client_id(client, fake_db, monkeypatch):
    _login(client, fake_db, STREAMERS)
    _bot(monkeypatch, OVERVIEW)
    body = client.get("/admin/stream-alerts").json()
    assert body["twitch"] == {"configured": True, "client_id": None, "updated_at": None}


def test_an_admin_sees_the_client_id(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    _bot(monkeypatch, OVERVIEW)
    assert client.get("/admin/stream-alerts").json()["twitch"]["client_id"] == "monid"


def test_update_relays_the_whole_card_and_explains_refusals(client, fake_db, monkeypatch):
    _login(client, fake_db, STREAMERS)
    sent = _bot(monkeypatch, {"status": "ok"})
    assert client.patch("/admin/stream-alerts/3", json=UPDATE).json() == {"ok": True}
    assert sent == [("/live-alerts/3/update", {"discord_channel_id": 1542735251468591144, "role_id": None,
                                               "message": "Live !", "enabled": False, "actor_id": 44})]
    for answer, code in (({"status": "not_found"}, 404), ({"status": "duplicate"}, 409),
                         ({"status": "bad_message"}, 422), ({"status": "bad_channel"}, 422), (None, 502)):
        _bot(monkeypatch, answer)
        assert client.patch("/admin/stream-alerts/3", json=UPDATE).status_code == code


def test_update_needs_the_whole_card(client, fake_db, monkeypatch):
    _login(client, fake_db, STREAMERS)
    sent = _bot(monkeypatch, {"status": "ok"})
    assert client.patch("/admin/stream-alerts/3", json={"enabled": False}).status_code == 422
    too_long = {**UPDATE, "message": "x" * 1001}
    assert client.patch("/admin/stream-alerts/3", json=too_long).status_code == 422 and sent == []


ROLES = [{"id": "900", "name": "Membre", "position": 20}, {"id": "77", "name": "Notif live", "position": 5}]


def _ranks(monkeypatch, top_position):
    async def fake_bot(method, path, **kw):
        if path == "/discord/roles":
            return {"roles": ROLES}
        if path.endswith("/rank"):
            return {"top_position": top_position, "is_owner": False}
        raise AssertionError(path)

    monkeypatch.setattr(admin_routes, "_bot", fake_bot)


def test_a_non_admin_only_pings_a_role_below_his_own(client, fake_db, monkeypatch):
    _login(client, fake_db, STREAMERS)
    sent = _bot(monkeypatch, {"status": "ok", "id": 3, "name": "ZeratoR"})
    _ranks(monkeypatch, 10)
    r = client.post("/admin/stream-alerts", json={**ALERT, "role_id": "900"})
    assert r.status_code == 403 and sent == []
    assert client.patch("/admin/stream-alerts/3", json={**UPDATE, "role_id": "900"}).status_code == 403
    assert [path for path, _ in sent] == ["/live-alerts"]  # fiche relue, rien d'écrit
    assert client.post("/admin/stream-alerts", json={**ALERT, "role_id": "77"}).status_code == 200
    assert client.post("/admin/stream-alerts", json={**ALERT, "role_id": "1"}).status_code == 422


def test_a_non_admin_keeps_a_higher_role_already_set_by_an_admin(client, fake_db, monkeypatch):
    _login(client, fake_db, STREAMERS)
    sent = _bot(monkeypatch, {"alerts": [{"id": 3, "role_id": "900"}], "status": "ok"})
    _ranks(monkeypatch, 10)
    assert client.patch("/admin/stream-alerts/3", json={**UPDATE, "role_id": "900"}).status_code == 200
    assert sent[-1][0] == "/live-alerts/3/update"


def test_an_admin_picks_any_role_the_bot_accepts(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    sent = _bot(monkeypatch, {"status": "ok", "id": 3, "name": "ZeratoR"})
    _ranks(monkeypatch, 0)
    assert client.post("/admin/stream-alerts", json={**ALERT, "role_id": "900"}).status_code == 200
    assert sent[0][1]["role_id"] == 900


def test_admin_adds_and_removes_with_the_session_identity(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    sent = _bot(monkeypatch, {"status": "ok", "id": 3, "name": "ZeratoR"})
    assert client.post("/admin/stream-alerts", json=ALERT).json() == {"id": 3, "name": "ZeratoR"}
    assert sent[0] == ("/live-alerts", {"platform": "twitch", "channel": "zerator", "message": None,
                                        "discord_channel_id": 1542735251468591144, "role_id": None, "actor_id": 42})
    assert client.delete("/admin/stream-alerts/3").status_code == 200
    assert sent[1][0] == "/live-alerts/3/remove"
    assert not [c for c in fake_db.calls if "live_sources" in c[1] or "bot_settings" in c[1]]
    actions = [c for c in fake_db.calls if "audit_events" in c[1]]
    assert len(actions) == 2  # ajout et retrait notés au journal


@pytest.mark.parametrize("answer, code", [
    ({"status": "refused"}, 422), ({"status": "duplicate"}, 409), ({"status": "unreachable"}, 424), (None, 502)])
def test_refusals(client, fake_db, monkeypatch, answer, code):
    _login(client, fake_db, ADMIN)
    _bot(monkeypatch, answer)
    assert client.post("/admin/stream-alerts", json=ALERT).status_code == code


# ── Recherche de chaîne Twitch ───────────────────────────────────────────────

SEARCH = "/admin/stream-alerts/twitch-search"
FOUND = {"status": "ok", "results": [{"login": "zerator", "name": "ZeratoR", "avatar": None, "live": True}]}


def test_search_relays_the_query_to_the_bot(client, fake_db, monkeypatch):
    _login(client, fake_db, STREAMERS)
    sent = _bot(monkeypatch, FOUND)
    r = client.get(SEARCH, params={"q": "zera&x=1"})
    assert r.status_code == 200 and r.json() == {"results": FOUND["results"]}
    assert sent == [("/live-alerts/twitch-search?q=zera%26x%3D1", None)]


@pytest.mark.parametrize("answer, code", [
    ({"status": "no_keys", "results": []}, 409), ({"status": "unreachable", "results": []}, 424), (None, 502),
])
def test_search_refusals(client, fake_db, monkeypatch, answer, code):
    _login(client, fake_db, STREAMERS)
    _bot(monkeypatch, answer)
    assert client.get(SEARCH, params={"q": "zera"}).status_code == code


def test_search_needs_the_right_and_two_characters(client, fake_db, monkeypatch):
    sent = _bot(monkeypatch, FOUND)
    _login(client, fake_db, STAFF)
    assert client.get(SEARCH, params={"q": "zera"}).status_code == 403
    fake_db.rules.clear()
    _login(client, fake_db, STREAMERS)
    assert client.get(SEARCH, params={"q": "z"}).status_code == 422
    assert sent == []
