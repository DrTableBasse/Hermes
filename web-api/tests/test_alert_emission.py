"""Alertes de web-api : embed, ping de l'utilisateur d'alerte et logs joints, sans aucun secret."""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx

import alert_format
import discord_webhook
import health_watch

PING = "279205522970902528"
WEBHOOK = "https://discord.com/api/webhooks/1/SECRETTOKEN"
NOW = datetime(2026, 11, 30, 20, 4, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


def _poster(monkeypatch, handler):
    monkeypatch.setenv("ALERT_WEBHOOK_URL", WEBHOOK)

    async def scenario(**kw):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await discord_webhook.send_webhook(client=client, **kw)
    return scenario


# ── Webhook : embed, mention, multipart ──────────────────────────────────────

def test_webhook_embed_ping_et_mentions_limitees(monkeypatch):
    monkeypatch.setenv("ALERT_PING_USER_ID", PING)
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(204)
    scenario = _poster(monkeypatch, handler)
    assert run(scenario(content="", embed={"title": "t"}, kind="bot_down")) is True
    assert run(scenario(content="", embed={"title": "t"}, kind="bot_recovered")) is True
    assert seen[0]["content"] == f"<@{PING}>" and seen[0]["embeds"] == [{"title": "t"}]
    assert seen[0]["allowed_mentions"] == {"parse": [], "users": [PING]}
    assert seen[1]["content"] == "" and seen[1]["allowed_mentions"] == {"parse": []}


def test_webhook_sans_identifiant_de_ping(monkeypatch):
    monkeypatch.setenv("ALERT_PING_USER_ID", "")
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(204)
    run(_poster(monkeypatch, handler)(content="", embed={"title": "t"}, kind="bot_down"))
    assert seen[0]["content"] == "" and seen[0]["allowed_mentions"] == {"parse": []}


def test_webhook_fichier_en_multipart(monkeypatch):
    monkeypatch.setenv("ALERT_PING_USER_ID", PING)
    seen = {}

    def handler(request):
        seen["type"] = request.headers["content-type"]
        seen["body"] = request.content
        return httpx.Response(204)
    scenario = _poster(monkeypatch, handler)
    assert run(scenario(content="", embed={"title": "t"}, kind="bot_down",
                        file=("logs-bot-20261130-2104.txt", b"ligne un\n"))) is True
    assert seen["type"].startswith("multipart/form-data")
    body = seen["body"]
    assert b'name="payload_json"' in body and b'filename="logs-bot-20261130-2104.txt"' in body
    assert b"ligne un" in body and PING.encode() in body


def test_webhook_en_echec_ne_logge_pas_l_url(monkeypatch, caplog):
    def handler(request):
        raise httpx.ConnectError("hors ligne")
    with caplog.at_level(logging.DEBUG):
        assert run(_poster(monkeypatch, handler)(content="x")) is False
    assert "SECRETTOKEN" not in caplog.text


# ── Dernier contrôle du bot ──────────────────────────────────────────────────

def _alive(monkeypatch, fake_db, last, bot_reply):
    fake_db.rules.clear()  # la première règle correspondante gagne : on repart de zéro à chaque appel
    fake_db.on("from bot_heartbeats", last)

    async def bot_get(path, timeout=1.5):
        return bot_reply
    monkeypatch.setattr(health_watch, "bot_get", bot_get)
    return run(health_watch.bot_alive(NOW))


def test_bot_alive_releve_le_dernier_controle(monkeypatch, fake_db):
    assert _alive(monkeypatch, fake_db, NOW - timedelta(seconds=400), {"ok": True}) is False
    assert health_watch.last_check == {"heartbeat_age_s": 400, "api_ok": None}
    assert _alive(monkeypatch, fake_db, None, {"ok": True}) is False
    assert health_watch.last_check == {"heartbeat_age_s": None, "api_ok": None}
    assert _alive(monkeypatch, fake_db, NOW - timedelta(seconds=30), {"ok": True}) is True
    assert health_watch.last_check == {"heartbeat_age_s": 30, "api_ok": True}
    assert _alive(monkeypatch, fake_db, NOW - timedelta(seconds=30), None) is False
    assert health_watch.last_check == {"heartbeat_age_s": 30, "api_ok": False}


def test_champs_de_l_alerte_bot(monkeypatch):
    monkeypatch.setenv("GIT_SHA", "abc1234")
    monkeypatch.setattr(health_watch, "last_check", {"heartbeat_age_s": 400, "api_ok": False})
    champs = dict(health_watch.bot_fields(NOW, 3))
    assert champs["Service"] == "bot" and champs["Détecté à"] == "21:04" and champs["Échecs consécutifs"] == "3"
    assert champs["Dernier pouls"] == "il y a 400 s" and champs["API interne du bot"] == "ne répond pas"
    assert champs["Version"] == "abc1234"
    monkeypatch.setattr(health_watch, "last_check", {"heartbeat_age_s": None, "api_ok": None})
    champs = dict(health_watch.bot_fields(NOW, 1))
    assert champs["Dernier pouls"] == "aucun" and champs["API interne du bot"] == "inconnu"


# ── _emit enrichi ────────────────────────────────────────────────────────────

def _capter(monkeypatch, refuse_avec_fichier=False):
    appels, pushes = [], []

    async def fake_webhook(text="", **kw):
        appels.append((text, kw))
        return not (refuse_avec_fichier and kw.get("file"))

    async def fake_admins(title, body):
        pushes.append(body)
    monkeypatch.setattr(health_watch, "send_webhook", fake_webhook)
    monkeypatch.setattr(health_watch.push_jobs, "notify_admins", fake_admins)
    return appels, pushes


def test_emit_enrichi_embed_fichier_nettoye_et_push(monkeypatch, tmp_path):
    valeur_secrete = "-".join(["zz", "valeur", "unique", "9876543"])  # fausse valeur, construite à l'exécution
    (tmp_path / "bot.log").write_text(
        f"avant la chute\ntoken=CANARI123456\nfuite {valeur_secrete}\n", encoding="utf-8")
    monkeypatch.setenv("BOT_API_TOKEN", valeur_secrete)
    appels, pushes = _capter(monkeypatch)
    run(health_watch._emit("🔴 le bot ne répond plus", "bot_down", fields=[("Service", "bot")],
                           log_files=[str(tmp_path / "bot.log"), str(tmp_path / "web-api.log")], service="bot"))
    text, kw = appels[0]
    assert kw["kind"] == "bot_down" and "bot" in kw["embed"]["title"]
    nom, contenu = kw["file"]
    texte = contenu.decode("utf-8")
    assert nom.startswith("logs-bot-") and "avant la chute" in texte
    assert "CANARI123456" not in texte and "valeur-unique" not in texte
    assert pushes == ["🔴 le bot ne répond plus"]


def test_emit_nettoyage_en_echec_pas_de_fichier(monkeypatch, tmp_path):
    (tmp_path / "bot.log").write_text("quelque chose\n", encoding="utf-8")

    def boom(*a, **k):
        raise RuntimeError("panne du nettoyage")
    monkeypatch.setattr(alert_format, "redact", boom)
    appels, _ = _capter(monkeypatch)
    run(health_watch._emit("🔴 le bot ne répond plus", "bot_down",
                           log_files=[str(tmp_path / "bot.log")], service="bot"))
    kw = appels[0][1]
    assert kw.get("file") is None
    assert any(f["name"] == "Logs" and "omis" in f["value"] for f in kw["embed"]["fields"])


def test_emit_fichiers_absents_embed_seul(monkeypatch, tmp_path):
    appels, _ = _capter(monkeypatch)
    run(health_watch._emit("🔴 le bot ne répond plus", "bot_down", log_files=[str(tmp_path / "rien.log")]))
    kw = appels[0][1]
    assert kw.get("file") is None and kw["embed"]["title"]


def test_emit_envoi_avec_fichier_refuse_reessaie_sans(monkeypatch, tmp_path):
    (tmp_path / "bot.log").write_text("une ligne\n", encoding="utf-8")
    appels, pushes = _capter(monkeypatch, refuse_avec_fichier=True)
    run(health_watch._emit("🔴 le bot ne répond plus", "bot_down", log_files=[str(tmp_path / "bot.log")]))
    assert len(appels) == 2 and appels[0][1].get("file") and not appels[1][1].get("file")
    assert len(pushes) == 1


def test_emit_ne_leve_jamais_meme_si_la_construction_echoue(monkeypatch):
    appels, pushes = _capter(monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("embed impossible")
    monkeypatch.setattr(health_watch, "build_embed", boom)
    run(health_watch._emit("🔴 le bot ne répond plus", "bot_down"))
    assert appels[0] == ("🔴 le bot ne répond plus", {}) and pushes == ["🔴 le bot ne répond plus"]
