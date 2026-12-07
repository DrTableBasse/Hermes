"""Salons des publicités : lecture en base, écriture relayée au bot."""
import asyncio

import pytest
from fastapi import HTTPException

from routes import shop

USER = {"sub": "1"}


@pytest.fixture(autouse=True)
def allowed(monkeypatch):
    monkeypatch.setattr(shop, "require_permission", lambda user, perm: None)


@pytest.fixture(autouse=True)
def database(fake_db):
    """Lecture de l'ancien salon et ligne du journal passent par la base factice."""
    return fake_db


def relay(monkeypatch, answer):
    sent = []

    async def bot_post(path, json=None, timeout=0):
        sent.append((path, json))
        return answer
    monkeypatch.setattr(shop.bot_client, "bot_post", bot_post)
    return sent


def test_ids_stay_strings_for_the_browser(monkeypatch):
    async def fetchrow(sql, *a):
        return {"channel_id": 1325060615211061279}
    monkeypatch.setattr(shop.db, "fetchrow", fetchrow)
    assert asyncio.run(shop.ad_channels(USER)) == {"channel_id": "1325060615211061279"}


def test_the_bot_receives_integers(monkeypatch):
    sent = relay(monkeypatch, {"ok": True})
    asyncio.run(shop.set_ad_channels(shop.AdChannelsIn(channel_id="1325060615211061279"), USER))
    assert sent == [("/ads/channels", {"channel_id": 1325060615211061279})]


@pytest.mark.parametrize("answer,code", [(None, 502), ({"ok": False, "problem": "visible par tous"}, 409)])
def test_a_refusal_is_reported(monkeypatch, answer, code):
    relay(monkeypatch, answer)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(shop.set_ad_channels(shop.AdChannelsIn(), USER))
    assert caught.value.status_code == code
