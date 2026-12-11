"""Adresses saisies sur le site : seules les adresses publiques sont contactées."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from aiohttp import web  # noqa: E402

from utils import public_http  # noqa: E402


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "172.18.0.3", "192.168.10.230", "169.254.169.254",
                                     "0.0.0.0", "::1", "fd00::1", "::ffff:10.0.0.1", "100.64.0.1", "224.0.0.1"])
def test_adresse_interne(address):
    assert not public_http.is_public(address)


def test_adresse_publique():
    assert public_http.is_public("1.1.1.1") and public_http.is_public("2606:4700:4700::1111")


class _Names:
    def __init__(self, *hosts):
        self.hosts = hosts

    async def resolve(self, host, port=0, family=0):
        return [{"hostname": host, "host": h, "port": port, "family": family, "proto": 0, "flags": 0}
                for h in self.hosts]

    async def close(self):
        pass


def test_nom_qui_pointe_en_interne_refuse():
    resolver = public_http.PublicResolver(_Names("10.0.0.5"))
    with pytest.raises(OSError):
        asyncio.run(resolver.resolve("interne.example"))
    assert resolver.refused


def test_les_adresses_internes_sont_ecartees_du_lot():
    resolver = public_http.PublicResolver(_Names("10.0.0.5", "1.1.1.1"))
    assert [e["host"] for e in asyncio.run(resolver.resolve("mixte.example"))] == ["1.1.1.1"]


@pytest.mark.parametrize("url", ["http://127.0.0.1/x.png", "http://[::1]/x.png", "http://localhost:8001/health",
                                 "file:///etc/passwd", "ftp://example.com/x",
                                 # écritures qu'aiohttp ramène à 127.0.0.1
                                 "http://１２７.0.0.1:8001/x", "http://127。0。0。1/", "http://①②⑦.0.0.1/"])
def test_jamais_contactee(url):
    with pytest.raises(public_http.Refused):
        asyncio.run(public_http.content_type(url))


def test_redirection_vers_l_interne_refusee(monkeypatch):
    """Un serveur « public » (ici local, déclaré tel) qui renvoie vers le réseau interne."""
    async def scenario():
        async def redirect(request):
            raise web.HTTPFound("http://10.0.0.5/secret.png")
        app = web.Application()
        app.router.add_get("/", redirect)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        real = public_http.is_public
        monkeypatch.setattr(public_http, "is_public", lambda a: a == "127.0.0.1" or real(a))
        try:
            await public_http.content_type(f"http://127.0.0.1:{port}/")
        finally:
            await runner.cleanup()

    with pytest.raises(public_http.Refused):
        asyncio.run(scenario())
