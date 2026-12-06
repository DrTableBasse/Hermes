"""API interne : ouvrir un ticket de panneau et rafraîchir le message (appelées par le site)."""
import os
import sys
import types
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

try:
    import prometheus_client  # noqa: F401
    import api  # noqa: E402
except ImportError:
    _stub = types.ModuleType("prometheus_client")
    _stub.CONTENT_TYPE_LATEST = "text/plain"
    _stub.generate_latest = lambda *a, **k: b""
    sys.modules["prometheus_client"] = _stub
    try:
        import api  # noqa: E402
    finally:
        del sys.modules["prometheus_client"]

from cogs.tickets import ticket_panel  # noqa: E402
from utils.moderation import automod_actions  # noqa: E402
from utils.tickets import ticket_types

TOKEN = "jeton-de-test"
H = {"Authorization": f"Bearer {TOKEN}"}
BODY = {"user_id": 7, "type_id": 1, "answers": ["Mon rang", "Il est faux"]}


@pytest.fixture
def env(monkeypatch):
    st = NS(calls=[], member=NS(id=7), status="opened", errors=[], published="msg", publish_error=None)
    guild = NS(id=99)

    async def find_member(g, uid):
        return st.member if uid == 7 else None

    async def create(bot, g, member, type_id, answers):
        st.calls.append((member.id, type_id, list(answers)))
        return ticket_types.OpenResult(st.status, NS(id=555) if st.status == "opened" else None, list(st.errors))

    async def publish(bot, g, channel=None):
        if st.publish_error:
            raise st.publish_error
        return st.published

    monkeypatch.setattr(api, "BOT_API_TOKEN", TOKEN)
    monkeypatch.setattr(api, "_get_guild", lambda: guild)
    monkeypatch.setattr(api, "_bot", NS())
    monkeypatch.setattr(automod_actions, "find_member", find_member)
    monkeypatch.setattr(ticket_types, "create_ticket_from_type", create)
    monkeypatch.setattr(ticket_panel, "publish_panel", publish)
    return st, TestClient(api.app)


def test_token_is_required(env):
    _, client = env
    assert client.post("/tickets/open", json=BODY).status_code in (401, 403)
    assert client.post("/tickets/panel/refresh").status_code in (401, 403)


def test_opened_ticket_returns_channel_and_guild(env):
    st, client = env
    r = client.post("/tickets/open", json=BODY, headers=H)
    assert r.status_code == 200
    assert r.json() == {"status": "opened", "channel_id": "555", "guild_id": "99", "errors": []}
    assert st.calls == [(7, 1, ["Mon rang", "Il est faux"])]


@pytest.mark.parametrize("status", ["already", "invalid", "unavailable", "failed"])
def test_every_other_status_is_relayed_without_channel(env, status):
    st, client = env
    st.status, st.errors = status, ["x"] if status == "invalid" else []
    body = client.post("/tickets/open", json=BODY, headers=H).json()
    assert body["status"] == status and body["channel_id"] is None and body["errors"] == st.errors


def test_unknown_member_is_reported_without_creating_anything(env):
    st, client = env
    body = client.post("/tickets/open", json={**BODY, "user_id": 8}, headers=H).json()
    assert body["status"] == "not_member" and st.calls == []


def test_member_lookup_failure_is_a_failed_status_not_a_crash(env, monkeypatch):
    st, client = env

    async def boom(g, uid):
        raise discord.HTTPException(NS(status=500, reason="x"), "boom")

    monkeypatch.setattr(automod_actions, "find_member", boom)
    assert client.post("/tickets/open", json=BODY, headers=H).json()["status"] == "failed"


def test_body_is_validated(env):
    _, client = env
    assert client.post("/tickets/open", json={**BODY, "answers": ["a"] * 6}, headers=H).status_code == 422
    assert client.post("/tickets/open", json={**BODY, "answers": ["x" * 1001]}, headers=H).status_code == 422
    assert client.post("/tickets/open", json={"user_id": 7}, headers=H).status_code == 422


def test_refresh_reports_whether_the_message_was_updated(env):
    st, client = env
    assert client.post("/tickets/panel/refresh", headers=H).json() == {"ok": True, "updated": True}
    st.published = None
    assert client.post("/tickets/panel/refresh", headers=H).json() == {"ok": True, "updated": False}


def test_refresh_survives_a_discord_error(env):
    st, client = env
    st.publish_error = discord.Forbidden(NS(status=403, reason="x"), "no")
    assert client.post("/tickets/panel/refresh", headers=H).json() == {"ok": False, "updated": False}
