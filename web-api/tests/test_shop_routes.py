"""Boutique côté site : lecture, achat relayé au bot, administration."""
import asyncpg
import pytest

from limiter import limiter
from middleware import auth_middleware
from routes import shop

ITEM = {"kind": "title", "name": "Roi", "description": "", "price": 10, "role_id": None, "duration_days": None,
        "enabled": True}


@pytest.fixture
def env(client, fake_db, monkeypatch):
    st = {"posts": [], "result": {"status": "bought", "balance": 4}, "check": {"problem": None},
          "client": client, "db": fake_db}
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def post(path, json=None, timeout=1.5):
        st["posts"].append((path, json))
        return st["result"]

    async def get(path, timeout=1.5):
        return st["check"]
    monkeypatch.setattr(shop.bot_client, "bot_post", post)
    monkeypatch.setattr(shop.bot_client, "bot_get", get)

    def as_user(perms=(), sub="9"):
        async def session(token):
            return {"sub": sub, "is_admin": False, "is_redacteur": False, "permissions": frozenset(perms)}
        monkeypatch.setattr(auth_middleware, "_fetch_session", session)
        client.cookies.set("better-auth.session_token", "tok")
    st["as_user"] = as_user
    return st


def test_the_shop_needs_a_session(env):
    assert env["client"].get("/shop").status_code == 401
    assert env["client"].post("/shop/buy", json={"item_id": 1}).status_code == 401


def test_overview_is_scoped_to_the_session_user(env):
    env["as_user"]()
    env["db"].on("FROM wallets", {"balance": 42, "infinite": False})
    body = env["client"].get("/shop").json()
    assert body == {"balance": 42, "infinite": False, "daily_cap": 60, "items": [], "purchases": [], "history": []}
    assert all(c[2] == (9,) for c in env["db"].calls if "user_id = $1" in c[1])


def test_buy_uses_the_session_identity_only(env):
    env["as_user"]()
    r = env["client"].post("/shop/buy", json={"item_id": 3, "user_id": 1})
    assert r.json() == {"balance": 4}
    assert env["posts"] == [("/shop/buy", {"user_id": 9, "item_id": 3})]


@pytest.mark.parametrize("status,code", [("funds", 409), ("owned", 409), ("unavailable", 404),
                                         ("not_member", 403), ("role_unavailable", 409), ("failed", 502)])
def test_refusals_become_http_errors(env, status, code):
    env["as_user"]()
    env["result"] = {"status": status}
    assert env["client"].post("/shop/buy", json={"item_id": 3}).status_code == code


def test_bot_down_is_502(env):
    env["as_user"]()
    env["result"] = None
    assert env["client"].post("/shop/buy", json={"item_id": 3}).status_code == 502


@pytest.mark.parametrize("method,path,body", [
    ("get", "/shop/admin/items", None), ("post", "/shop/admin/items", ITEM), ("put", "/shop/admin/items/1", ITEM),
    ("delete", "/shop/admin/items/1", None),
    ("post", "/shop/admin/pieces", {"user_id": "5", "amount": 1, "reason": "x"}),
])
def test_administration_requires_settings_manage(env, method, path, body):
    env["as_user"](("tickets.manage",))
    r = env["client"].request(method.upper(), path, json=body)
    assert r.status_code == 403 and env["posts"] == []


def test_creating_a_title(env):
    env["as_user"](("settings.manage",))
    env["db"].on("INSERT INTO shop_items", {"id": 8})
    assert env["client"].post("/shop/admin/items", json=ITEM).json() == {"id": 8}


def test_a_role_item_is_checked_by_the_bot(env):
    env["as_user"](("settings.manage",))
    env["check"] = {"problem": "Ce rôle donne des pouvoirs."}
    r = env["client"].post("/shop/admin/items", json={**ITEM, "kind": "role", "role_id": "77"})
    assert r.status_code == 422 and "pouvoirs" in r.json()["detail"]
    env["check"] = None
    assert env["client"].post("/shop/admin/items", json={**ITEM, "kind": "role", "role_id": "77"}).status_code == 502


@pytest.mark.parametrize("patch", [{"price": 0}, {"name": ""}, {"kind": "role"}, {"role_id": "5"},
                                   {"kind": "money"}, {"duration_days": 0}])
def test_invalid_items(env, patch):
    env["as_user"](("settings.manage",))
    assert env["client"].post("/shop/admin/items", json={**ITEM, **patch}).status_code == 422


def test_staff_movement_records_who_did_it(env):
    env["as_user"](("settings.manage",))
    env["db"].on("FROM user_voice_data", "Sam")
    env["result"] = {"applied": -3, "balance": 1}
    r = env["client"].post("/shop/admin/pieces", json={"user_id": "5", "amount": -3, "reason": "abus"})
    assert r.json() == {"applied": -3, "balance": 1}
    assert env["posts"][0][1] == {"user_id": 5, "amount": -3, "reason": "abus", "actor": "Sam"}


def test_public_title(env):
    env["db"].on("kind = 'title'", "Roi")
    assert env["client"].get("/shop/titles/5").json() == {"title": "Roi"}
    assert env["client"].get("/shop/titles/abc").status_code == 422


def test_an_item_used_by_an_open_raffle_is_not_deleted(env):
    env["as_user"](("settings.manage",))

    def refuse(sql, *args):
        raise asyncpg.RestrictViolationError("tombola ouverte")
    env["db"].on("DELETE FROM shop_items", refuse)
    r = env["client"].delete("/shop/admin/items/3")
    assert r.status_code == 409 and "tombola" in r.json()["detail"]


def test_events_need_a_session_and_use_its_identity(env):
    assert env["client"].get("/shop/events").status_code == 401
    assert env["client"].post("/shop/events/3/stake", json={"qty": 1}).status_code == 401
    env["as_user"]()
    env["check"] = {"events": [{"id": 3}]}
    assert env["client"].get("/shop/events").json() == {"events": [{"id": 3}]}
    env["result"] = {"status": "ok", "balance": 2}
    r = env["client"].post("/shop/events/3/stake", json={"qty": 2, "choice": 1, "user_id": 1})
    assert r.json() == {"balance": 2}
    assert env["posts"] == [("/shop/events/3/stake", {"user_id": 9, "choice": 1, "qty": 2})]


@pytest.mark.parametrize("status,code", [("closed", 409), ("funds", 409), ("creator", 403), ("other_choice", 409),
                                         ("max", 409), ("not_member", 403)])
def test_stake_refusals(env, status, code):
    env["as_user"]()
    env["result"] = {"status": status}
    assert env["client"].post("/shop/events/3/stake", json={"qty": 1}).status_code == code


@pytest.mark.parametrize("body", [{"qty": 0}, {"qty": 101}, {"qty": 1, "choice": 4}, {}])
def test_stake_validation(env, body):
    env["as_user"]()
    assert env["client"].post("/shop/events/3/stake", json=body).status_code == 422
    assert env["posts"] == []
