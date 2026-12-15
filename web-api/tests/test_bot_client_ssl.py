"""Un appel au bot ne recharge pas les certificats.

``httpx.AsyncClient()`` sans ``verify=`` relit tout le magasin de certificats à chaque construction, de façon
synchrone : la boucle de web-api est bloquée pendant ce temps, pour une API interne en ``http://``.
"""
import asyncio
import ssl

import pytest

import bot_client
from routes import admin


@pytest.fixture
def context_loads(monkeypatch):
    loads = []
    real = ssl.create_default_context

    def counting(*args, **kwargs):
        loads.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ssl, "create_default_context", counting)
    return loads


async def _against_fake_bot(monkeypatch, call):
    async def answer(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\ncontent-length: 11\r\nconnection: close\r\n\r\n{\"ok\":true}")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    monkeypatch.setenv("BOT_API_URL", url)
    monkeypatch.setattr(admin, "BOT_API_URL", url)
    monkeypatch.setenv("BOT_API_TOKEN", "jeton-de-test")  # « Bearer » seul est un en-tête refusé
    monkeypatch.setattr(admin, "BOT_API_TOKEN", "jeton-de-test")
    async with server:
        return await call()


@pytest.mark.parametrize("call", [
    lambda: bot_client.bot_get("/live"),
    lambda: admin._bot("get", "/commands"),
], ids=["bot_client", "admin"])
def test_un_appel_au_bot_ne_recharge_pas_les_certificats(monkeypatch, context_loads, call):
    assert asyncio.run(_against_fake_bot(monkeypatch, call)) == {"ok": True}
    assert context_loads == []
