"""API interne : discussion d'un ticket depuis le site."""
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

from utils.tickets import ticket_chat  # noqa: E402


TOKEN = "jeton-de-test"
H = {"Authorization": f"Bearer {TOKEN}"}

POST = {"author_id": 42, "author_name": "Ricardo", "avatar_url": "https://cdn/a.png", "content": "Salut"}


@pytest.fixture
def env(monkeypatch):
    st = NS(fetch_args=None, post_args=None, fetched={"status": "open", "messages": [{"id": "1"}]},
            posted={"status": "sent", "id": "9"})
    guild = NS(id=99)

    async def fetch(g, cid, after):
        st.fetch_args = (cid, after)
        return st.fetched

    async def post(g, cid, author_id, name, avatar_url, content, image=None):
        st.post_args = (cid, author_id, name, avatar_url, content)
        st.image = image
        return st.posted

    monkeypatch.setattr(api, "BOT_API_TOKEN", TOKEN)
    monkeypatch.setattr(api, "_get_guild", lambda: guild)
    monkeypatch.setattr(api, "_bot", NS())
    monkeypatch.setattr(ticket_chat, "fetch_messages", fetch)
    monkeypatch.setattr(ticket_chat, "post_site_message", post)
    return st, TestClient(api.app)


def test_token_is_required(env):
    _, client = env
    assert client.get("/tickets/channel/55/messages").status_code in (401, 403)
    assert client.post("/tickets/channel/55/messages", json=POST).status_code in (401, 403)


def test_messages_are_relayed_with_the_after_cursor(env):
    st, client = env
    r = client.get("/tickets/channel/55/messages?after=123", headers=H)
    assert r.status_code == 200 and r.json() == {"status": "open", "messages": [{"id": "1"}]}
    assert st.fetch_args == (55, 123)
    client.get("/tickets/channel/55/messages", headers=H)
    assert st.fetch_args == (55, None)


def test_messages_of_an_unknown_ticket_channel_are_a_404(env):
    st, client = env
    st.fetched = None
    assert client.get("/tickets/channel/55/messages", headers=H).status_code == 404


def test_post_relays_the_author_and_content(env):
    st, client = env
    r = client.post("/tickets/channel/55/messages", json=POST, headers=H)
    assert r.status_code == 200 and r.json() == {"status": "sent", "id": "9"}
    assert st.post_args == (55, 42, "Ricardo", "https://cdn/a.png", "Salut")


def test_post_statuses_map_to_http_codes(env):
    st, client = env
    for status, code in (("closed", 409), ("unknown", 404), ("invalid", 422)):
        st.posted = {"status": status, "id": None}
        assert client.post("/tickets/channel/55/messages", json=POST, headers=H).status_code == code


def test_post_body_is_validated(env):
    _, client = env
    assert client.post("/tickets/channel/55/messages", json={**POST, "content": "x" * 1001}, headers=H).status_code == 422
    assert client.post("/tickets/channel/55/messages", json={"content": "x"}, headers=H).status_code == 422


def test_a_discord_error_is_a_502_not_a_crash(env, monkeypatch):
    _, client = env

    async def boom(*a, **k):
        raise discord.Forbidden(NS(status=403, reason="x"), "no")

    monkeypatch.setattr(ticket_chat, "fetch_messages", boom)
    monkeypatch.setattr(ticket_chat, "post_site_message", boom)
    assert client.get("/tickets/channel/55/messages", headers=H).status_code == 502
    assert client.post("/tickets/channel/55/messages", json=POST, headers=H).status_code == 502


def test_an_image_is_decoded_and_relayed(env):
    import base64
    st, client = env
    raw = bytes([0x89]) + b"PNG" + b"0" * 10
    r = client.post("/tickets/channel/55/messages", json={**POST, "content": "", "image_b64": base64.b64encode(raw).decode()}, headers=H)
    assert r.status_code == 200 and st.image == raw


def test_a_broken_or_oversized_image_payload_is_a_422(env):
    _, client = env
    assert client.post("/tickets/channel/55/messages", json={**POST, "image_b64": "!!pas du base64!!"}, headers=H).status_code == 422
    huge = "A" * (7 * 1024 * 1024 + 10)
    assert client.post("/tickets/channel/55/messages", json={**POST, "image_b64": huge}, headers=H).status_code == 422


def test_without_text_nor_image_the_body_is_refused(env):
    st, client = env
    st.posted = {"status": "invalid", "id": None}
    assert client.post("/tickets/channel/55/messages", json={**POST, "content": ""}, headers=H).status_code == 422
