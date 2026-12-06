"""Anniversaires : lecture, saisie (birthday_set) et retrait par le membre connecté."""
from datetime import datetime, timezone

import pytest

NEXT = datetime(2027, 1, 4, 23, 30, tzinfo=timezone.utc)  # le 05/01 à Paris


@pytest.fixture(autouse=True)
def _fresh():
    from limiter import limiter
    limiter.reset()


def test_session_required(client, fake_db):
    assert client.get("/birthday/me").status_code == 401
    assert client.put("/birthday/me", json={"day": 1, "month": 1}).status_code == 401
    assert client.delete("/birthday/me").status_code == 401
    assert fake_db.calls == []


def test_get_none(member_session, fake_db):
    assert member_session.get("/birthday/me").json() == {"birthday": None}


def test_get_own(member_session, fake_db):
    fake_db.on("FROM birthdays", {"day": 29, "month": 2, "next_change": NEXT})
    assert member_session.get("/birthday/me").json() == {
        "birthday": {"day": 29, "month": 2, "next_change": NEXT.isoformat()}}
    assert fake_db.calls[-1][2] == (1,)


@pytest.mark.parametrize("status", ["ok", "unchanged"])
def test_put_accepted(member_session, fake_db, status):
    fake_db.on("birthday_set", {"status": status, "next_change": NEXT})
    r = member_session.put("/birthday/me", json={"day": 6, "month": 12, "user_id": 99})
    assert r.status_code == 200 and r.json() == {"status": status}
    assert fake_db.calls[-1][2] == (1, 6, 12)


def test_put_impossible_date(member_session, fake_db):
    fake_db.on("birthday_set", {"status": "invalid", "next_change": None})
    r = member_session.put("/birthday/me", json={"day": 31, "month": 4})
    assert r.status_code == 422 and "n'existe pas" in r.json()["detail"]


@pytest.mark.parametrize("body", [{"day": 0, "month": 1}, {"day": 32, "month": 1}, {"day": 1, "month": 13}])
def test_put_out_of_range(member_session, fake_db, body):
    assert member_session.put("/birthday/me", json=body).status_code == 422
    assert fake_db.calls == []


def test_put_too_soon_gives_paris_date(member_session, fake_db):
    fake_db.on("birthday_set", {"status": "too_soon", "next_change": NEXT})
    r = member_session.put("/birthday/me", json={"day": 1, "month": 1})
    assert r.status_code == 409 and "05/01/2027" in r.json()["detail"]


def test_delete(member_session, fake_db):
    assert member_session.delete("/birthday/me").json() == {"ok": True}
    method, sql, args = fake_db.calls[-1]
    assert sql.startswith("DELETE FROM birthdays") and args == (1,)


def test_writes_rate_limited(member_session, fake_db):
    codes = [member_session.delete("/birthday/me").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
