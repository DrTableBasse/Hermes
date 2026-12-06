"""Alertes de santé du bot : surveillance de web-api et compteur d'erreurs."""
import asyncio
import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import discord
from aiohttp import web

from utils.core import health_alerts, settings
from utils.core.alerting import DownTracker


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

    async def send(text, kind):
        sent.append((text, kind))

    async def scenario():
        tracker = DownTracker(threshold=3)
        now = datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc)
        for i, ok in enumerate([False, False, False, False, True, True]):
            await health_alerts.watch_step(tracker, ok, i * 60, now, send)
    run(scenario())
    assert len(sent) == 2
    assert "ne répond plus" in sent[0][0] and "rétabli" in sent[1][0]
    assert [kind for _, kind in sent] == ["web_api_down", "web_api_recovered"]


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


# --- Alertes enrichies : embed, ping, logs joints -------------------------------------------

import io

from utils.core import alert_format

PING = "279205522970902528"
NOW = datetime(2026, 11, 30, 20, 4, tzinfo=timezone.utc)


def test_probe_web_api_donne_le_detail_du_controle():
    async def scenario():
        out = []
        for status in (200, 500):
            runner, url = await _serve(status)
            out.append(await health_alerts.probe_web_api(url))
            await runner.cleanup()
        out.append(await health_alerts.probe_web_api("http://127.0.0.1:9/health", timeout=1))
        return out
    ok, ko, mort = run(scenario())
    assert ok.ok is True and ok.detail.startswith("HTTP 200")
    assert ko.ok is False and ko.detail.startswith("HTTP 500")
    assert mort.ok is False and mort.detail and not mort.detail.startswith("HTTP")


def test_champs_de_l_alerte_web_api(monkeypatch):
    monkeypatch.setenv("GIT_SHA", "abc1234")
    champs = dict(health_alerts.web_api_fields(NOW, 3, "HTTP 503 en 12 ms"))
    assert champs["Service"] == "web-api" and champs["Détecté à"] == "21:04"
    assert champs["Échecs consécutifs"] == "3" and champs["Dernier contrôle"] == "HTTP 503 en 12 ms"
    assert champs["Version"] == "abc1234"
    monkeypatch.delenv("GIT_SHA")
    assert dict(health_alerts.web_api_fields(NOW, 1, "x"))["Version"] == "inconnue"


class _Salon:
    def __init__(self, echecs=0):
        self.appels = []
        self._echecs = echecs

    async def send(self, content=None, **kw):
        self.appels.append((content, kw))
        if self._echecs:
            self._echecs -= 1
            raise RuntimeError("Discord refuse")


def _brancher(monkeypatch, salon):
    async def configured(guild, key):
        return salon if key == "alert_channel" else None
    monkeypatch.setattr(settings, "configured_channel", configured)


def _envoyer(kind="web_api_down", **kw):
    return run(health_alerts.send_alert(SimpleNamespace(), "🔴 web-api ne répond plus", kind=kind,
                                        fields=[("Service", "web-api")], now=NOW, **kw))


def test_embed_ping_et_mentions_limitees(monkeypatch):
    monkeypatch.setenv("ALERT_PING_USER_ID", PING)
    salon = _Salon()
    _brancher(monkeypatch, salon)
    _envoyer()
    content, kw = salon.appels[0]
    assert content == f"<@{PING}>"
    assert isinstance(kw["embed"], discord.Embed) and "web-api" in kw["embed"].title
    am = kw["allowed_mentions"]
    assert am.everyone is False and am.roles is False and [u.id for u in am.users] == [int(PING)]


def test_pas_de_ping_sur_un_retablissement_ni_sans_identifiant(monkeypatch):
    salon = _Salon()
    _brancher(monkeypatch, salon)
    monkeypatch.setenv("ALERT_PING_USER_ID", PING)
    _envoyer(kind="web_api_recovered")
    monkeypatch.setenv("ALERT_PING_USER_ID", "")
    _envoyer(kind="web_api_down")
    assert salon.appels[0][0] is None and salon.appels[1][0] is None
    assert salon.appels[1][1]["allowed_mentions"].users is False or not salon.appels[1][1]["allowed_mentions"].users


def test_fichier_de_logs_nettoye(monkeypatch, tmp_path):
    valeur_secrete = "-".join(["zz", "valeur", "unique", "9876543"])  # fausse valeur, construite à l'exécution
    (tmp_path / "web-api.log").write_text(
        f"ok\ntoken=CANARI123456\nrelance avec {valeur_secrete}\n", encoding="utf-8")
    monkeypatch.setenv("DISCORD_TOKEN", valeur_secrete)
    monkeypatch.setenv("ALERT_PING_USER_ID", PING)
    salon = _Salon()
    _brancher(monkeypatch, salon)
    _envoyer(log_files=[str(tmp_path / "web-api.log"), str(tmp_path / "bot.log")], service="web-api")
    fichier = salon.appels[0][1]["file"]
    assert fichier.filename == "logs-web-api-20261130-2104.txt"
    texte = fichier.fp.read().decode("utf-8")
    assert "ok" in texte and "CANARI123456" not in texte and "valeur-unique" not in texte


def test_nettoyage_en_echec_pas_de_fichier(monkeypatch, tmp_path):
    (tmp_path / "bot.log").write_text("quelque chose\n", encoding="utf-8")

    def boom(*a, **k):
        raise RuntimeError("panne du nettoyage")
    monkeypatch.setattr(alert_format, "redact", boom)
    salon = _Salon()
    _brancher(monkeypatch, salon)
    _envoyer(log_files=[str(tmp_path / "bot.log")], service="bot")
    kw = salon.appels[0][1]
    assert kw.get("file") is None
    assert any(f.name == "Logs" and "omis" in f.value for f in kw["embed"].fields)


def test_fichiers_absents_alerte_sans_fichier(monkeypatch, tmp_path):
    salon = _Salon()
    _brancher(monkeypatch, salon)
    _envoyer(log_files=[str(tmp_path / "rien.log")])
    kw = salon.appels[0][1]
    assert kw.get("file") is None and isinstance(kw["embed"], discord.Embed)


def test_envoi_avec_fichier_refuse_reessaie_sans_fichier(monkeypatch, tmp_path):
    (tmp_path / "bot.log").write_text("une ligne\n", encoding="utf-8")
    salon = _Salon(echecs=1)
    _brancher(monkeypatch, salon)
    _envoyer(log_files=[str(tmp_path / "bot.log")])
    assert len(salon.appels) == 2
    assert salon.appels[0][1].get("file") is not None and salon.appels[1][1].get("file") is None


def test_envoi_qui_echoue_toujours_ne_leve_pas(monkeypatch):
    salon = _Salon(echecs=5)
    _brancher(monkeypatch, salon)
    _envoyer()  # ne lève pas
