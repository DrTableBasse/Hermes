"""API interne de la boutique."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
from utils.economy import shop  # noqa: E402

H = {"Authorization": "Bearer t"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "BOT_API_TOKEN", "t")
    monkeypatch.setattr(api, "_get_guild", lambda: "G")
    calls = []

    async def buy(g, u, i):
        calls.append((g, u, i))
        return {"status": "bought", "balance": 1}

    async def move(u, a, r, who):
        calls.append((u, a, r, who))
        return {"applied": a, "balance": 5}

    async def problem(g, r):
        return "non" if r == 2 else None
    monkeypatch.setattr(shop, "buy", buy)
    monkeypatch.setattr(shop, "staff_move", move)
    monkeypatch.setattr(shop, "role_problem", problem)
    c = TestClient(api.app)
    c.calls = calls
    return c


def test_token_required(client):
    assert client.post("/shop/buy", json={"user_id": 1, "item_id": 2}).status_code in (401, 403)


def test_buy_and_staff_movement(client):
    assert client.post("/shop/buy", json={"user_id": 1, "item_id": 2}, headers=H).json()["status"] == "bought"
    body = {"user_id": 1, "amount": -3, "reason": "triche", "actor": "Sam"}
    assert client.post("/shop/pieces", json=body, headers=H).json() == {"applied": -3, "balance": 5}
    assert client.calls == [("G", 1, 2), (1, -3, "triche", "Sam")]


@pytest.mark.parametrize("amount,reason", [(0, "x"), (100001, "x"), (5, ""), (5, "   ")])
def test_a_movement_needs_an_amount_and_a_reason(client, amount, reason):
    body = {"user_id": 1, "amount": amount, "reason": reason, "actor": "Sam"}
    assert client.post("/shop/pieces", json=body, headers=H).status_code == 422


def test_role_check(client):
    assert client.get("/shop/roles/2/check", headers=H).json() == {"problem": "non"}
    assert client.get("/shop/roles/3/check", headers=H).json() == {"problem": None}
