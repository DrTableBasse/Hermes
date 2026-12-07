"""Clés Twitch saisies sur le site : vérifiées, chiffrées en base, jamais renvoyées, priorité sur le .env."""
import asyncio
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
from utils import live_alerts as live  # noqa: E402
from utils import twitch_credentials as creds  # noqa: E402

CID, SECRET = "abc123abc123abc123abc123abc123", "zzz999zzz999zzz999zzz999zzz999"
H = {"Authorization": "Bearer t"}


def run(coro):
    return asyncio.run(coro)


class FakeDB:
    def __init__(self):
        self.rows = {}

    async def execute(self, sql, *args):
        if sql.startswith("DELETE"):
            self.rows.pop(args[0], None)
        else:
            key, value, user = args
            self.rows[key] = {"value": value, "updated_at": datetime(2026, 12, 7, tzinfo=timezone.utc)}

    async def fetchrow(self, sql, key):
        return self.rows.get(key)


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(creds, "db_manager", fake)
    monkeypatch.setattr(creds, "BOT_API_TOKEN", "t")
    monkeypatch.delenv("TWITCH_CLIENT_ID", raising=False)
    monkeypatch.delenv("TWITCH_CLIENT_SECRET", raising=False)
    return fake


def twitch_answers(monkeypatch, status):
    sent = []

    async def request(method, url, **kw):
        sent.append(kw.get("data"))
        return status, '{"access_token": "x", "expires_in": 3600}' if status == 200 else ""

    monkeypatch.setattr(live, "_request", request)
    return sent


def test_accepted_keys_are_stored_encrypted_and_win_over_env(db, monkeypatch):
    monkeypatch.setenv("TWITCH_CLIENT_ID", "envid")
    monkeypatch.setenv("TWITCH_CLIENT_SECRET", "envsecret")
    assert run(creds.current()) == ("envid", "envsecret")
    sent = twitch_answers(monkeypatch, 200)
    assert run(creds.save(f" {CID} ", SECRET, 42)) == "ok"
    assert sent[0]["client_id"] == CID and sent[0]["client_secret"] == SECRET
    stored = db.rows[creds.KEY]["value"]
    assert SECRET not in stored and CID not in stored
    assert run(creds.current()) == (CID, SECRET)
    status = run(creds.status())
    assert status == {"source": "site", "client_id": CID, "updated_at": "2026-12-07T00:00:00+00:00"}
    assert SECRET not in str(status)
    run(creds.clear())
    assert run(creds.current()) == ("envid", "envsecret") and run(creds.status())["source"] == "env"


@pytest.mark.parametrize("twitch_status, result", [(400, "refused"), (403, "refused"), (0, "unreachable"), (503, "unreachable")])
def test_unverified_keys_are_never_stored(db, monkeypatch, twitch_status, result):
    twitch_answers(monkeypatch, twitch_status)
    assert run(creds.save(CID, SECRET, 42)) == result
    assert db.rows == {} and run(creds.current()) is None
    assert run(creds.status()) == {"source": None, "client_id": None, "updated_at": None}


@pytest.mark.parametrize("client_id, secret", [("", SECRET), (CID, ""), ("a b", SECRET), (CID, "x" * 201)])
def test_malformed_keys_are_refused_without_calling_twitch(db, monkeypatch, client_id, secret):
    sent = twitch_answers(monkeypatch, 200)
    assert run(creds.save(client_id, secret, 42)) == "invalid"
    assert sent == [] and db.rows == {}


def test_changed_server_token_makes_the_stored_keys_unreadable_not_fatal(db, monkeypatch):
    twitch_answers(monkeypatch, 200)
    run(creds.save(CID, SECRET, 42))
    monkeypatch.setattr(creds, "BOT_API_TOKEN", "autre")
    assert run(creds.current()) is None and run(creds.status())["source"] is None


def test_saving_forgets_the_previous_twitch_token(db, monkeypatch):
    monkeypatch.setitem(live._token, "value", "ancien")
    twitch_answers(monkeypatch, 200)
    run(creds.save(CID, SECRET, 42))
    assert live._token["value"] is None


def test_internal_api(db, monkeypatch):
    monkeypatch.setattr(api, "BOT_API_TOKEN", "t")
    twitch_answers(monkeypatch, 200)
    client = TestClient(api.app)
    assert client.get("/integrations/twitch").status_code in (401, 403)
    body = {"client_id": CID, "client_secret": SECRET, "actor_id": 42}
    assert client.post("/integrations/twitch", json=body, headers=H).json() == {"status": "ok"}
    answer = client.get("/integrations/twitch", headers=H)
    assert answer.json()["source"] == "site" and SECRET not in answer.text
    assert client.post("/integrations/twitch/clear", headers=H).json() == {"status": "ok"}
    assert db.rows == {}
