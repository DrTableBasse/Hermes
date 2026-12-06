"""API interne : rapport, vérification des nouveaux et contestations (appelées par le site)."""
import os
import sys
import types
from types import SimpleNamespace as NS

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

from utils.moderation import appeal_actions, appeal_store, member_check_actions, member_check_store  # noqa: E402
from utils.moderation import moderation_report  # noqa: E402

TOKEN = "jeton-de-test"
H = {"Authorization": f"Bearer {TOKEN}"}
BODY = {"actor_name": "Alice"}


@pytest.fixture
def env(monkeypatch):
    st = NS(appeal_calls=[], check_calls=[], appeal_row={"id": 3, "user_id": 2, "status": "open"},
            check_row={"id": 8, "user_id": 2, "status": "pending"}, outcome="approved")
    guild = NS(id=1, get_member=lambda i: NS(display_name="Jean") if i == 7 else None)

    async def get_appeal(i):
        return st.appeal_row if i == 3 else None

    async def decide_appeal(bot, g, row, *, accept, by):
        st.appeal_calls.append((accept, by))
        return True

    async def get_check(i):
        return st.check_row if i == 8 else None

    async def decide_check(g, row, *, kick, by):
        st.check_calls.append((kick, by))
        return st.outcome

    async def collect(gid, start, end):
        st.window = (start, end)
        return moderation_report.ReportStats(start, end, {"spam": 4}, [(7, 5)], {"open": 1}, {"warn": 2}, {}, {})

    monkeypatch.setattr(api, "BOT_API_TOKEN", TOKEN)
    monkeypatch.setattr(api, "_get_guild", lambda: guild)
    monkeypatch.setattr(api, "_bot", NS())
    monkeypatch.setattr(appeal_store, "get_appeal", get_appeal)
    monkeypatch.setattr(appeal_actions, "decide_appeal", decide_appeal)
    monkeypatch.setattr(member_check_store, "get_check", get_check)
    monkeypatch.setattr(member_check_actions, "decide_check", decide_check)
    monkeypatch.setattr(moderation_report, "collect_stats", collect)
    with TestClient(api.app) as client:
        st.http = client
        yield st


def test_every_route_needs_the_token(env):
    assert env.http.get("/moderation/report").status_code in (401, 403)
    assert env.http.post("/moderation/appeals/3/accept", json=BODY).status_code in (401, 403)
    assert env.http.post("/moderation/checks/8/approve", json=BODY).status_code in (401, 403)


def test_report_covers_seven_days_and_serialises_ids_as_strings(env):
    body = env.http.get("/moderation/report", headers=H).json()
    start, end = env.window
    assert (end - start).days == 7
    assert body["infractions"] == {"spam": 4} and body["top_members"] == [{"user_id": "7", "name": "Jean", "count": 5}]
    assert body["sanctions"] == {"warn": 2}


def test_appeal_accept_and_reject_forward_the_actor(env):
    assert env.http.post("/moderation/appeals/3/accept", headers=H, json=BODY).json() == {"ok": True}
    env.http.post("/moderation/appeals/3/reject", headers=H, json=BODY)
    assert env.appeal_calls == [(True, "Alice"), (False, "Alice")]


def test_unknown_appeal_or_action_is_404(env):
    assert env.http.post("/moderation/appeals/99/accept", headers=H, json=BODY).status_code == 404
    assert env.http.post("/moderation/appeals/3/delete", headers=H, json=BODY).status_code == 404


def test_check_decision_is_forwarded_and_reports_the_outcome(env):
    env.outcome = "kicked"
    body = env.http.post("/moderation/checks/8/kick", headers=H, json=BODY).json()
    assert body == {"ok": True, "outcome": "kicked"} and env.check_calls == [(True, "Alice")]


def test_failed_kick_is_not_ok(env):
    env.outcome = "failed"
    assert env.http.post("/moderation/checks/8/kick", headers=H, json=BODY).json()["ok"] is False


def test_check_already_decided_is_not_decided_again(env):
    env.check_row = {"id": 8, "user_id": 2, "status": "approved"}
    body = env.http.post("/moderation/checks/8/approve", headers=H, json=BODY).json()
    assert body == {"ok": False, "outcome": "approved"} and env.check_calls == []


def test_unknown_check_is_404(env):
    assert env.http.post("/moderation/checks/99/approve", headers=H, json=BODY).status_code == 404
