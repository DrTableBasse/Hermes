"""API interne : POST /members/present (purge RGPD, ne jamais effacer un membre présent ou banni)."""
import asyncio
import os
import sys
import types
from types import SimpleNamespace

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

TOKEN = "jeton-de-test"


class FakeGuild:
    def __init__(self, members, banned, chunked=True, bans_error=None):
        self.chunked = chunked
        self._members = {i: SimpleNamespace(id=i) for i in members}
        self._banned = banned
        self._bans_error = bans_error

    def get_member(self, user_id):
        return self._members.get(user_id)

    async def bans(self, limit=None):
        self.bans_calls = getattr(self, 'bans_calls', 0) + 1
        if self._bans_error:
            raise self._bans_error
        for i in self._banned:
            yield SimpleNamespace(user=SimpleNamespace(id=i))


@pytest.fixture(autouse=True)
def _sans_cache_des_bans(monkeypatch):
    monkeypatch.setattr(api, "_bans_cache", None)


def _client(monkeypatch, guild):
    monkeypatch.setattr(api, "BOT_API_TOKEN", TOKEN)
    monkeypatch.setattr(api, "_get_guild", lambda: guild)
    client = TestClient(api.app)
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    return client


def test_present_repond_membres_et_bannis(monkeypatch):
    http = _client(monkeypatch, FakeGuild([1, 2], [3]))
    r = http.post("/members/present", json={"ids": [1, 3, 4]})
    assert r.status_code == 200
    assert r.json() == {"present": [1], "banned": [3]}


def test_present_503_si_cache_incomplet(monkeypatch):
    http = _client(monkeypatch, FakeGuild([1], [], chunked=False))
    assert http.post("/members/present", json={"ids": [1]}).status_code == 503


def test_present_503_si_bans_illisibles(monkeypatch):
    err = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Permissions")
    http = _client(monkeypatch, FakeGuild([1], [], bans_error=err))
    assert http.post("/members/present", json={"ids": [1]}).status_code == 503


def test_present_refuse_sans_jeton(monkeypatch):
    http = _client(monkeypatch, FakeGuild([1], []))
    r = http.post("/members/present", json={"ids": [1]}, headers={"Authorization": "Bearer faux"})
    assert r.status_code == 401


def test_present_refuse_plus_de_500_ids(monkeypatch):
    http = _client(monkeypatch, FakeGuild([1], []))
    assert http.post("/members/present", json={"ids": list(range(501))}).status_code == 422
    assert http.post("/members/present", json={"ids": list(range(500))}).status_code == 200


def test_present_503_si_delai_depasse(monkeypatch):
    http = _client(monkeypatch, FakeGuild([1], [], bans_error=asyncio.TimeoutError()))
    assert http.post("/members/present", json={"ids": [1]}).status_code == 503


def test_present_bans_en_cache_un_seul_appel(monkeypatch):
    guild = FakeGuild([1], [3])
    http = _client(monkeypatch, guild)
    assert http.post("/members/present", json={"ids": [3]}).json()["banned"] == [3]
    assert http.post("/members/present", json={"ids": [3]}).json()["banned"] == [3]
    assert guild.bans_calls == 1


def test_present_echec_des_bans_jamais_mis_en_cache(monkeypatch):
    guild = FakeGuild([1], [3], bans_error=asyncio.TimeoutError())
    http = _client(monkeypatch, guild)
    assert http.post("/members/present", json={"ids": [3]}).status_code == 503
    guild._bans_error = None
    assert http.post("/members/present", json={"ids": [3]}).json()["banned"] == [3]
