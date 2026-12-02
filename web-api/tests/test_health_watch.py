"""Surveillance du bot par web-api : pouls, webhook Discord, erreurs 5xx."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import discord_webhook
import health_watch
from alerting import DownTracker

NOW = datetime(2026, 11, 30, 20, 4, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


# ── Webhook ──────────────────────────────────────────────────────────────────

def test_webhook_sans_url_ne_touche_pas_au_reseau(monkeypatch):
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)

    def boom(*a, **k):
        raise AssertionError("aucun appel réseau attendu")
    monkeypatch.setattr(httpx, "AsyncClient", boom)
    assert run(discord_webhook.send_webhook("x")) is False


def test_webhook_envoie_le_message_sans_aucune_mention(monkeypatch):
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://discord.com/api/webhooks/1/abc")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(204)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await discord_webhook.send_webhook("coucou", client=client)
    assert run(scenario()) is True
    assert seen["url"] == "https://discord.com/api/webhooks/1/abc"
    assert seen["body"] == {"content": "coucou", "allowed_mentions": {"parse": []}}


def test_webhook_ne_leve_jamais(monkeypatch):
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://discord.com/api/webhooks/1/abc")

    def handler(request):
        raise httpx.ConnectError("hors ligne")

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await discord_webhook.send_webhook("x", client=client)
    assert run(scenario()) is False


# ── Pouls du bot ─────────────────────────────────────────────────────────────

def _alive(monkeypatch, fake_db, last, bot_reply):
    fake_db.on("from bot_heartbeats", last)

    async def bot_get(path, timeout=1.5):
        return bot_reply
    monkeypatch.setattr(health_watch, "bot_get", bot_get)
    return run(health_watch.bot_alive(NOW))


def test_bot_vivant_si_pouls_recent_et_api_repond(monkeypatch, fake_db):
    assert _alive(monkeypatch, fake_db, NOW - timedelta(minutes=1), {"status": "ok"}) is True


def test_bot_mort_si_pouls_vieux_de_plus_de_3_minutes(monkeypatch, fake_db):
    assert _alive(monkeypatch, fake_db, NOW - timedelta(minutes=5), {"status": "ok"}) is False


def test_bot_mort_si_api_interne_muette(monkeypatch, fake_db):
    assert _alive(monkeypatch, fake_db, NOW - timedelta(seconds=30), None) is False


def test_base_illisible_donne_inconnu_et_non_panne(monkeypatch, fake_db):
    def boom(sql, *args):
        raise RuntimeError("base injoignable")
    fake_db.on("from bot_heartbeats", boom)

    async def bot_get(path, timeout=1.5):
        return None
    monkeypatch.setattr(health_watch, "bot_get", bot_get)
    assert run(health_watch.bot_alive(NOW)) is None


# ── Boucle de surveillance ───────────────────────────────────────────────────

def test_trois_pannes_un_message_puis_retablissement():
    sent = []
    kinds = []

    async def send(text, kind):
        sent.append(text)
        kinds.append(kind)

    async def scenario():
        tracker = DownTracker(threshold=3)
        for i, alive in enumerate([False, False, False, False, True]):
            await health_watch.watch_step(tracker, alive, i * 60, NOW, send)
    run(scenario())
    assert len(sent) == 2
    assert "le bot ne répond plus" in sent[0] and "21:04" in sent[0]
    assert "rétabli" in sent[1]
    assert kinds == ["bot_down", "bot_recovered"]


def test_etat_inconnu_ne_compte_pas_comme_un_echec():
    sent = []

    async def send(text, kind):
        sent.append(text)

    async def scenario():
        tracker = DownTracker(threshold=3)
        for i, alive in enumerate([None, None, None, None]):
            await health_watch.watch_step(tracker, alive, i * 60, NOW, send)
    run(scenario())
    assert sent == []


# ── Compteur de 5xx ──────────────────────────────────────────────────────────

def _app_with_counter(limit=10):
    state = health_watch.ErrorState()
    app = FastAPI()
    app.add_middleware(health_watch.ServerErrorCounter, state=state, limit=limit)

    @app.get("/ok")
    async def ok():
        return {"ok": True}

    @app.get("/panne")
    async def panne():
        raise RuntimeError("boom")

    @app.get("/cinq-cents")
    async def cinq_cents():
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail="indisponible")
    return app, state


def test_dix_reponses_5xx_levent_l_alerte_pas_neuf():
    app, state = _app_with_counter()
    client = TestClient(app, raise_server_exceptions=False)
    for _ in range(9):
        client.get("/cinq-cents")
    client.get("/ok")
    assert state.pending is False
    client.get("/cinq-cents")
    assert state.pending is True


def test_exception_non_geree_compte_comme_une_5xx():
    app, state = _app_with_counter(limit=2)
    client = TestClient(app, raise_server_exceptions=False)
    client.get("/panne")
    client.get("/panne")
    assert state.pending is True


def test_les_4xx_ne_comptent_pas():
    app, state = _app_with_counter(limit=2)
    client = TestClient(app, raise_server_exceptions=False)
    for _ in range(5):
        client.get("/inexistant")
    assert state.pending is False


# ── Push aux administrateurs ─────────────────────────────────────────────────

def test_l_alerte_part_aussi_en_push_aux_admins_abonnes(monkeypatch):
    calls = []

    async def fake_webhook(text, **kw):
        calls.append(("webhook", text))
        return True

    async def fake_admins(title, body):
        calls.append(("push", body))

    monkeypatch.setattr(health_watch, "send_webhook", fake_webhook)
    monkeypatch.setattr(health_watch.push_jobs, "notify_admins", fake_admins)
    run(health_watch._emit("🔴 le bot ne répond plus"))
    assert calls == [("webhook", "🔴 le bot ne répond plus"), ("push", "🔴 le bot ne répond plus")]
