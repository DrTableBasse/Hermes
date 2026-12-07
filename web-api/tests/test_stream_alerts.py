"""Alertes live et clés depuis le site : administrateurs seulement, relais vers le bot, refus expliqués."""
import pytest

import bot_client

ADMIN = {"discordId": "42", "isAdmin": True, "isRedacteur": False, "sitePermissions": []}
STAFF = {"discordId": "43", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["admin.view", "settings.manage"]}
ALERT = {"platform": "twitch", "channel": "zerator", "discord_channel_id": "1542735251468591144", "role_id": None}
ROUTES = [
    ("get", "/admin/stream-alerts", None), ("post", "/admin/stream-alerts", ALERT),
    ("delete", "/admin/stream-alerts/3", None),
    ("put", "/admin/integrations/twitch", {"client_id": "a", "client_secret": "b"}),
    ("delete", "/admin/integrations/twitch", None),
    ("put", "/admin/integrations/youtube", {"api_key": "k"}), ("delete", "/admin/integrations/youtube", None),
]


def _login(client, fake_db, row):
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


@pytest.mark.parametrize("method, path, body", ROUTES)
def test_no_site_right_is_enough(client, fake_db, monkeypatch, method, path, body):
    _login(client, fake_db, STAFF)
    sent = _bot(monkeypatch, {"status": "ok"})
    r = client.request(method.upper(), path, json=body)
    assert r.status_code == 403 and sent == []


def test_admin_adds_and_removes_with_the_session_identity(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    sent = _bot(monkeypatch, {"status": "ok", "id": 3, "name": "ZeratoR"})
    assert client.post("/admin/stream-alerts", json=ALERT).json() == {"id": 3, "name": "ZeratoR"}
    assert sent[0] == ("/live-alerts", {"platform": "twitch", "channel": "zerator",
                                        "discord_channel_id": 1542735251468591144, "role_id": None, "actor_id": 42})
    assert client.delete("/admin/stream-alerts/3").status_code == 200
    assert sent[1][0] == "/live-alerts/3/remove"
    assert not [c for c in fake_db.calls if "live_sources" in c[1] or "bot_settings" in c[1]]


@pytest.mark.parametrize("answer, code", [
    ({"status": "refused"}, 422), ({"status": "duplicate"}, 409), ({"status": "unreachable"}, 502), (None, 502)])
def test_refusals(client, fake_db, monkeypatch, answer, code):
    _login(client, fake_db, ADMIN)
    _bot(monkeypatch, answer)
    assert client.post("/admin/stream-alerts", json=ALERT).status_code == code
