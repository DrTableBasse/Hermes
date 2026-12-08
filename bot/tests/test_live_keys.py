"""Clés Twitch et YouTube saisies sur le site : vérifiées, chiffrées en base, jamais renvoyées."""
import asyncio
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
from utils import live_alerts as live  # noqa: E402
from utils import live_keys as keys  # noqa: E402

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
        elif sql.startswith("UPDATE"):
            key, value, old = args
            if self.rows.get(key, {}).get("value") == old:
                self.rows[key]["value"] = value
        else:
            key, value, user = args
            self.rows[key] = {"value": value, "updated_at": datetime(2026, 12, 7, tzinfo=timezone.utc)}

    async def fetchrow(self, sql, key):
        return self.rows.get(key)


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(keys, "db_manager", fake)
    monkeypatch.setattr(keys, "BOT_API_TOKEN", "t")
    monkeypatch.setattr(keys, "SECRETS_KEY", "")
    return fake


def platform_answers(monkeypatch, status):
    sent = []

    async def request(method, url, **kw):
        sent.append((url, kw))
        return status, '{"access_token": "x", "expires_in": 3600}' if status == 200 else ""

    monkeypatch.setattr(live, "_request", request)
    return sent


YT_KEY = "AIza" + "y" * 35


def test_accepted_keys_are_stored_encrypted(db, monkeypatch):
    sent = platform_answers(monkeypatch, 200)
    assert run(keys.save_twitch(f" {CID} ", SECRET, 42)) == "ok"
    assert sent[0][1]["data"]["client_id"] == CID and sent[0][1]["data"]["client_secret"] == SECRET
    stored = db.rows[keys.TWITCH]["value"]
    assert SECRET not in stored and CID not in stored
    assert run(keys.twitch()) == (CID, SECRET)
    status = run(keys.twitch_status())
    assert status == {"configured": True, "client_id": CID, "updated_at": "2026-12-07T00:00:00+00:00"}
    run(keys.clear_twitch())
    assert run(keys.twitch()) is None


def test_youtube_key_is_checked_in_a_header_and_never_returned(db, monkeypatch):
    sent = platform_answers(monkeypatch, 200)
    assert run(keys.save_youtube(YT_KEY, 42)) == "ok"
    url, kw = sent[0]
    assert YT_KEY not in url and "key" not in kw["params"] and kw["headers"] == {"X-Goog-Api-Key": YT_KEY}
    assert YT_KEY not in db.rows[keys.YOUTUBE]["value"] and run(keys.youtube()) == YT_KEY
    assert YT_KEY not in str(run(keys.youtube_status()))
    run(keys.clear_youtube())
    assert run(keys.youtube_status()) == {"configured": False, "updated_at": None}


@pytest.mark.parametrize("answer, result", [(400, "refused"), (403, "refused"), (0, "unreachable"), (503, "unreachable")])
def test_unverified_keys_are_never_stored(db, monkeypatch, answer, result):
    platform_answers(monkeypatch, answer)
    assert run(keys.save_twitch(CID, SECRET, 42)) == result and run(keys.save_youtube(YT_KEY, 42)) == result
    assert db.rows == {}
    assert run(keys.twitch_status()) == {"configured": False, "client_id": None, "updated_at": None}


@pytest.mark.parametrize("client_id, secret", [("", SECRET), (CID, ""), ("a b", SECRET), (CID, "x" * 201)])
def test_malformed_keys_are_refused_without_calling_twitch(db, monkeypatch, client_id, secret):
    sent = platform_answers(monkeypatch, 200)
    assert run(keys.save_twitch(client_id, secret, 42)) == "invalid" and run(keys.save_youtube("a b", 42)) == "invalid"
    assert sent == [] and db.rows == {}


def test_changed_server_token_makes_the_stored_keys_unreadable_not_fatal(db, monkeypatch):
    platform_answers(monkeypatch, 200)
    run(keys.save_twitch(CID, SECRET, 42))
    monkeypatch.setattr(keys, "BOT_API_TOKEN", "autre")
    assert run(keys.twitch()) is None and run(keys.twitch_status())["configured"] is False


def test_saving_forgets_the_previous_twitch_token(db, monkeypatch):
    monkeypatch.setitem(live._token, "value", "ancien")
    platform_answers(monkeypatch, 200)
    run(keys.save_twitch(CID, SECRET, 42))
    assert live._token["value"] is None


def test_internal_api(db, monkeypatch):
    monkeypatch.setattr(api, "BOT_API_TOKEN", "t")
    platform_answers(monkeypatch, 200)

    async def listing():
        return []

    monkeypatch.setattr(live, "listing", listing)
    client = TestClient(api.app)
    assert client.get("/live-alerts").status_code in (401, 403)
    body = {"client_id": CID, "client_secret": SECRET, "actor_id": 42}
    assert client.post("/integrations/twitch", json=body, headers=H).json() == {"status": "ok"}
    answer = client.get("/live-alerts", headers=H)
    assert answer.json()["twitch"]["configured"] is True and SECRET not in answer.text
    assert client.post("/integrations/twitch/clear", headers=H).json() == {"status": "ok"}
    assert db.rows == {}


def test_dedicated_key_survives_a_server_token_change(db, monkeypatch):
    platform_answers(monkeypatch, 200)
    monkeypatch.setattr(keys, "SECRETS_KEY", "s" * 64)
    run(keys.save_youtube(YT_KEY, 42))
    monkeypatch.setattr(keys, "BOT_API_TOKEN", "autre")
    assert run(keys.youtube()) == YT_KEY


def test_old_keys_are_re_encrypted_with_the_dedicated_key(db, monkeypatch):
    platform_answers(monkeypatch, 200)
    run(keys.save_twitch(CID, SECRET, 42))
    run(keys.save_youtube(YT_KEY, 42))
    before = {k: dict(v) for k, v in db.rows.items()}
    monkeypatch.setattr(keys, "SECRETS_KEY", "s" * 64)
    run(keys.migrate())
    for k, row in db.rows.items():
        assert row["value"] != before[k]["value"] and row["updated_at"] == before[k]["updated_at"]
    monkeypatch.setattr(keys, "BOT_API_TOKEN", "autre")
    assert run(keys.twitch()) == (CID, SECRET) and run(keys.youtube()) == YT_KEY


def test_without_dedicated_key_nothing_is_rewritten(db, monkeypatch):
    platform_answers(monkeypatch, 200)
    run(keys.save_youtube(YT_KEY, 42))
    before = db.rows[keys.YOUTUBE]["value"]
    run(keys.migrate())
    assert db.rows[keys.YOUTUBE]["value"] == before


def test_wrong_dedicated_key_leaves_the_stored_value_alone(db, monkeypatch):
    platform_answers(monkeypatch, 200)
    monkeypatch.setattr(keys, "SECRETS_KEY", "s" * 64)
    run(keys.save_youtube(YT_KEY, 42))
    before = db.rows[keys.YOUTUBE]["value"]
    monkeypatch.setattr(keys, "SECRETS_KEY", "r" * 64)
    assert run(keys.youtube()) is None and db.rows[keys.YOUTUBE]["value"] == before
