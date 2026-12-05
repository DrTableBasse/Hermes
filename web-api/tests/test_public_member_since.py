"""`GET /users/{id}/public` : `stats.member_since` vient de member_tenure."""
from datetime import datetime, timezone

import pytest


@pytest.fixture(autouse=True)
def _fresh():
    from limiter import limiter
    limiter.reset()


def _program(fake_db):
    fake_db.on("SELECT user_id, username, nickname", {
        "user_id": 5, "username": "u", "nickname": None, "discord_avatar": None})


def test_member_since_is_paris_day_only(client, fake_db):
    _program(fake_db)
    fake_db.on("SELECT joined_at FROM member_tenure WHERE user_id = $1",
               datetime(2022, 3, 11, 23, 30, tzinfo=timezone.utc))
    r = client.get("/users/5/public")
    assert r.status_code == 200
    assert r.json()["stats"]["member_since"] == "2022-03-12"
    assert [c[2] for c in fake_db.calls if "member_tenure" in c[1]] == [(5,)]


def test_member_since_absent(client, fake_db):
    _program(fake_db)
    r = client.get("/users/5/public")
    assert r.status_code == 200
    assert r.json()["stats"]["member_since"] is None
