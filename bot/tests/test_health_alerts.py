"""Alertes de santé du bot : surveillance de web-api et compteur d'erreurs."""
import asyncio
import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import discord
from aiohttp import web

from utils import health_alerts, settings
from utils.alerting import DownTracker


def run(coro):
    return asyncio.run(coro)


def test_message_de_panne_donne_l_heure_de_paris():
    text = health_alerts.format_alert("web_api_down", datetime(2026, 11, 30, 20, 4, tzinfo=timezone.utc))
    assert "web-api ne répond plus" in text and "21:04" in text


def test_messages_de_retablissement_et_d_erreurs():
    now = datetime(2026, 11, 30, 20, 4, tzinfo=timezone.utc)
    assert "rétabli" in health_alerts.format_alert("web_api_recovered", now)
    assert "erreurs" in health_alerts.format_alert("errors", now).lower()


async def _serve(status: int):
    app = web.Application()
    async def health(request):
        return web.Response(status=status, text="{}")
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, f"http://127.0.0.1:{port}/health"


def test_check_web_api_vrai_sur_200_faux_sur_500():
    async def scenario():
        out = []
        for status in (200, 500):
            runner, url = await _serve(status)
            out.append(await health_alerts.check_web_api(url))
            await runner.cleanup()
        return out
    assert run(scenario()) == [True, False]


def test_check_web_api_faux_quand_rien_n_ecoute():
    assert run(health_alerts.check_web_api("http://127.0.0.1:9/health", timeout=1)) is False


def test_trois_echecs_envoient_une_alerte_puis_un_retablissement():
    sent = []

    async def send(text):
        sent.append(text)

    async def scenario():
        tracker = DownTracker(threshold=3)
        now = datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc)
        for i, ok in enumerate([False, False, False, False, True, True]):
            await health_alerts.watch_step(tracker, ok, i * 60, now, send)
    run(scenario())
    assert len(sent) == 2
    assert "ne répond plus" in sent[0] and "rétabli" in sent[1]


def test_compteur_d_erreurs_leve_apres_20_erreurs_pas_avant():
    handler = health_alerts.ErrorCounterHandler(limit=20)
    log = logging.getLogger("test_health_alerts.errors")
    log.addHandler(handler)
    log.propagate = False
    try:
        for _ in range(19):
            log.error("boom")
        log.warning("pas compté")
        assert handler.pending is False
        log.error("boom")
        assert handler.pending is True
    finally:
        log.removeHandler(handler)


def test_alerte_envoyee_dans_le_salon_d_alerte_sans_mention(monkeypatch):
    calls = []

    class Channel:
        async def send(self, content, **kw):
            calls.append((content, kw))

    async def configured(guild, key):
        return Channel() if key == "alert_channel" else None
    monkeypatch.setattr(settings, "configured_channel", configured)
    run(health_alerts.send_alert(SimpleNamespace(), "x"))
    assert calls[0][0] == "x"
    assert isinstance(calls[0][1]["allowed_mentions"], discord.AllowedMentions)
    assert calls[0][1]["allowed_mentions"].everyone is False


def test_repli_sur_le_journal_d_administration(monkeypatch):
    seen = []

    class Channel:
        async def send(self, content, **kw):
            seen.append("journal")

    async def configured(guild, key):
        return Channel() if key == "admin_log_channel" else None
    monkeypatch.setattr(settings, "configured_channel", configured)
    run(health_alerts.send_alert(SimpleNamespace(), "x"))
    assert seen == ["journal"]


def test_aucun_salon_ne_leve_pas(monkeypatch):
    async def configured(guild, key):
        return None
    monkeypatch.setattr(settings, "configured_channel", configured)
    run(health_alerts.send_alert(SimpleNamespace(), "x"))  # ne lève pas
