"""API interne : routes automod (rechargement, audit, cas)."""
import dataclasses
import os
import sys
import types
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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

from utils.moderation import automod_actions, automod_audit, automod_store  # noqa: E402
from utils.moderation.automod_audit import AuditGap  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402

TOKEN = "jeton-de-test"


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(reloaded=[], lifted=[], kicked=[], fixed_args=None)
    role = SimpleNamespace(id=777129457227923456)
    guild = SimpleNamespace(id=1, get_role=lambda i: role if i == role.id else None)

    async def reload_config(gid):
        state.reloaded.append(gid)

    bot = SimpleNamespace(get_cog=lambda n: SimpleNamespace(reload_config=reload_config) if n == "AutomodCog" else None)

    async def load_config(gid):
        return dataclasses.replace(AutomodConfig.default(), audit_excluded_category_ids=(989815462755962890, 777116825250168852))

    async def get_case(i):
        return {"id": i, "status": "open"} if i == 4 else None

    async def lift(b, g, i, who):
        state.lifted.append((i, who))
        return True

    async def kick(b, g, i, who):
        state.kicked.append((i, who))
        return True

    async def run_audit(g, role_id, excluded=()):
        state.audit_excluded = tuple(excluded)
        return [AuditGap(12, "annonces", ("speak",), (20,))]

    async def apply(g, r, gaps):
        state.fixed_args = gaps
        return [12]

    monkeypatch.setattr(api, "BOT_API_TOKEN", TOKEN)
    monkeypatch.setattr(api, "_get_guild", lambda: guild)
    monkeypatch.setattr(api, "_bot", bot)
    monkeypatch.setattr(automod_store, "load_config", load_config)
    monkeypatch.setattr(automod_store, "get_case", get_case)
    monkeypatch.setattr(automod_actions, "lift_case", lift)
    monkeypatch.setattr(automod_actions, "kick_case", kick)
    monkeypatch.setattr(automod_audit, "run_audit", run_audit)
    monkeypatch.setattr(automod_audit, "apply_mute_overwrites", apply)
    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        state.http = client
        yield state


def test_routes_require_token(env):
    env.http.headers.pop("Authorization")
    assert env.http.post("/automod/reload").status_code in (401, 403)
    assert env.http.get("/automod/audit").status_code in (401, 403)


def test_reload_calls_cog(env):
    assert env.http.post("/automod/reload").json() == {"ok": True}
    assert env.reloaded == [1]


def test_audit_serializes_ids_as_strings(env):
    body = env.http.get("/automod/audit").json()
    assert body == {"gaps": [{"channel_id": "12", "name": "annonces", "missing": ["speak"],
                              "overridden_by": ["20"]}]}


def test_audit_fix_returns_fixed_ids(env):
    body = env.http.post("/automod/audit/fix", json={"actor_name": "Alice"}).json()
    assert body == {"fixed": ["12"]}
    assert env.fixed_args[0].channel_id == 12


def test_lift_passes_actor_name(env):
    assert env.http.post("/automod/cases/4/lift", json={"actor_name": "Alice"}).json() == {"ok": True}
    assert env.lifted == [(4, "Alice")]


def test_kick_passes_actor_name(env):
    assert env.http.post("/automod/cases/4/kick", json={"actor_name": "Alice"}).json() == {"ok": True}
    assert env.kicked == [(4, "Alice")]


def test_unknown_case_is_404(env):
    assert env.http.post("/automod/cases/99/lift", json={"actor_name": "Alice"}).status_code == 404
    assert env.lifted == []


def test_audit_and_fix_skip_the_configured_excluded_categories(env):
    env.http.get("/automod/audit")
    assert env.audit_excluded == (989815462755962890, 777116825250168852)
    env.audit_excluded = None
    env.http.post("/automod/audit/fix", json={"actor_name": "Alice"})
    assert env.audit_excluded == (989815462755962890, 777116825250168852)
