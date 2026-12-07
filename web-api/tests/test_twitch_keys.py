"""Clés Twitch depuis le site : droit requis, simple relais vers le bot, refus expliqués."""
import pytest

import bot_client

ADMIN = {"discordId": "42", "isAdmin": True, "isRedacteur": False, "sitePermissions": []}
USER = {"discordId": "43", "isAdmin": False, "isRedacteur": False, "sitePermissions": []}
KEYS = {"client_id": "abc123abc123", "client_secret": "zzz999zzz999"}


def _login(client, fake_db, row):
    fake_db.on("from session", row)
    client.cookies.set("better-auth.session_token", "tok")


def _bot(monkeypatch, answer):
    sent = []

    async def post(path, json=None, timeout=1.5):
        sent.append((path, json))
        return answer

    monkeypatch.setattr(bot_client, "bot_post", post)
    return sent


def test_requires_the_settings_right(client, fake_db, monkeypatch):
    _login(client, fake_db, USER)
    sent = _bot(monkeypatch, {"status": "ok"})
    assert client.get("/admin/integrations/twitch").status_code == 403
    assert client.put("/admin/integrations/twitch", json=KEYS).status_code == 403
    assert client.delete("/admin/integrations/twitch").status_code == 403
    assert sent == []


def test_keys_are_relayed_with_the_session_identity_and_not_written_here(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    sent = _bot(monkeypatch, {"status": "ok"})
    r = client.put("/admin/integrations/twitch", json=KEYS)
    assert r.status_code == 200 and KEYS["client_secret"] not in r.text
    assert sent == [("/integrations/twitch", {**KEYS, "actor_id": 42})]
    assert not [c for c in fake_db.calls if "bot_settings" in c[1].lower()]
    assert client.delete("/admin/integrations/twitch").status_code == 200
    assert sent[-1][0] == "/integrations/twitch/clear"


@pytest.mark.parametrize("answer, code", [
    ({"status": "refused"}, 422), ({"status": "invalid"}, 422), ({"status": "unreachable"}, 502), (None, 502)])
def test_refusals(client, fake_db, monkeypatch, answer, code):
    _login(client, fake_db, ADMIN)
    _bot(monkeypatch, answer)
    assert client.put("/admin/integrations/twitch", json=KEYS).status_code == code
