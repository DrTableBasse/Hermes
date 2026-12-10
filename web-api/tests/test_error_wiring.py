"""Erreurs de web-api et silence du bot : captation et envoi."""
import asyncio
import logging
import pathlib
from datetime import datetime, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import bot_client
import health_watch
from alerting import DownTracker
from error_reports import ErrorCapture, ErrorEvent, ReportPolicy, install
from routes import admin

ROOT = str(pathlib.Path(__file__).resolve().parents[1])
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def capture(monkeypatch):
    handler = ErrorCapture(ROOT)
    install(handler)
    monkeypatch.setattr(bot_client, "bot_is_down", False)
    yield handler
    for name in ("", "uvicorn", "uvicorn.error"):
        logging.getLogger(name).removeHandler(handler)


def transport(monkeypatch, answer):
    real = httpx.AsyncClient

    def handler(request):
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json={"detail": "non"})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))


def test_timeout_is_reported(monkeypatch, capture):
    transport(monkeypatch, httpx.ReadTimeout("lent"))
    assert asyncio.run(bot_client.bot_post("/automod/reload")) is None
    assert [e.signature for e in capture.drain()] == ["bot sans réponse"]


@pytest.mark.parametrize("status", [409, 500])
def test_refusal_and_bot_crash_are_not_reported(monkeypatch, capture, status):
    transport(monkeypatch, status)
    asyncio.run(bot_client.bot_post("/automod/reload"))
    assert capture.drain() == []


def test_admin_bot_connect_error_is_reported_and_still_raised(monkeypatch, capture):
    transport(monkeypatch, httpx.ConnectError("refusé"))
    with pytest.raises(httpx.ConnectError):
        asyncio.run(admin._bot("patch", "/discord/channels/123456789/template?x=9"))
    [event] = capture.drain()
    assert event.signature == "bot sans réponse"  # une seule alerte pour tout le bot muet
    assert "PATCH /discord/channels/:id/template" in event.summary


def test_nothing_while_bot_is_down(monkeypatch, capture):
    async def send(text, kind):
        pass

    async def scenario():
        tracker = DownTracker(threshold=1)
        await health_watch.watch_step(tracker, False, 0, NOW, send)
        await bot_client.bot_get("/automod/audit")
        assert capture.drain() == []
        await health_watch.watch_step(tracker, True, 60, NOW, send)
        await bot_client.bot_get("/automod/audit")
        assert len(capture.drain()) == 1

    transport(monkeypatch, httpx.ConnectError("refusé"))
    asyncio.run(scenario())


def test_health_probe_is_not_reported(monkeypatch, capture):
    transport(monkeypatch, httpx.ConnectError("refusé"))
    asyncio.run(bot_client.bot_get("/health"))
    assert capture.drain() == []


def test_unhandled_route_exception_is_logged_by_uvicorn_and_captured(capture):
    # uvicorn journalise sur « uvicorn.error » : c'est ce logger qui doit être couvert.
    logging.getLogger("uvicorn.error").error("Exception in ASGI application", exc_info=RuntimeError("route"))
    assert [e.signature.split(" ")[0] for e in capture.drain()] == ["RuntimeError"]


def test_main_installs_the_capture(client):
    for name in ("", "uvicorn", "uvicorn.error"):
        assert health_watch.error_capture in logging.getLogger(name).handlers


def test_report_sends_trace_and_does_not_push_repeats(monkeypatch):
    calls, pushes = [], []

    async def webhook(content="", **kw):
        calls.append(kw)
        return True

    async def admins(title, body):
        pushes.append(body)

    monkeypatch.setattr(health_watch, "send_webhook", webhook)
    monkeypatch.setattr(health_watch.push_jobs, "notify_admins", admins)
    monkeypatch.delenv("LOG_DIR", raising=False)
    policy, event = ReportPolicy(), ErrorEvent("KeyError a.py:2", "clef", "Traceback\nKeyError")

    asyncio.run(health_watch.report_errors([event], policy, 0.0, NOW))
    asyncio.run(health_watch.report_errors([event], policy, 3601.0, NOW))

    assert [c["kind"] for c in calls] == ["crash", "crash_repeat"]
    assert b"Traceback" in calls[0]["file"][1]
    assert {f["name"]: f["value"] for f in calls[0]["embed"]["fields"]}["Erreur"] == "KeyError a.py:2"
    assert len(pushes) == 1


def test_unsent_alert_is_returned_summary_redacted_and_pushed_once(monkeypatch):
    sent, pushes, answers = [], [], [False, False, True]

    async def webhook(content="", **kw):
        sent.append(kw)
        return answers.pop(0)

    async def admins(title, body):
        pushes.append(body)

    monkeypatch.setattr(health_watch, "send_webhook", webhook)
    monkeypatch.setattr(health_watch.push_jobs, "notify_admins", admins)
    monkeypatch.delenv("LOG_DIR", raising=False)
    secret = "https://discord.com/api/webhooks/123456/abcdefghij"
    policy, event = ReportPolicy(), ErrorEvent("s", "x" * 180 + " " + secret, "t")

    left = asyncio.run(health_watch.report_errors([event], policy, 0.0, NOW))
    assert left == [event]
    event.attempts = 1  # ce que fait ErrorCapture.requeue
    assert asyncio.run(health_watch.report_errors(left, policy, 15.0, NOW)) == []
    assert len(pushes) == 1 and "webhooks/123456" not in pushes[0]
    assert sent[-1]["kind"] == "crash"


def test_failed_page_read_is_logged_as_an_error(client, fake_db, caplog):
    def boom(sql, *args):
        raise RuntimeError("base")

    fake_db.on("site_pages", boom)
    assert client.get("/pages/reglement").status_code == 503
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_real_server_route_crash_reaches_the_capture(client, capture):
    """Pile réelle (tous les middlewares de ``main.app``) servie par uvicorn."""
    import socket
    import threading
    import time

    import uvicorn

    import main

    async def boum():
        raise LookupError("route")

    main.app.add_api_route("/essai-boum", boum)
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, lifespan="off",
                                               log_level="warning"))
        install(capture)  # Config remet les loggers d'uvicorn à zéro
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.01)
        assert httpx.get(f"http://127.0.0.1:{port}/essai-boum").status_code == 500
        server.should_exit = True
        thread.join(5)
    finally:
        main.app.router.routes[:] = [r for r in main.app.router.routes if getattr(r, "path", "") != "/essai-boum"]
    assert [e.signature.split(" ")[0] for e in capture.drain()] == ["LookupError"]


def test_export_timeout_is_logged_as_an_error(monkeypatch, caplog):
    from fastapi import HTTPException

    from routes import me_export

    async def slow(sub, now):
        await asyncio.sleep(5)

    me_export.reset_limits()
    monkeypatch.setattr(me_export, "build_export", slow)
    monkeypatch.setattr(me_export, "TIMEOUT_S", 0.01)
    with pytest.raises(HTTPException):
        asyncio.run(me_export.export_me(user={"sub": "1"}))
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]


@pytest.mark.parametrize("status,detail,reported", [
    (401, "Invalid token", True),
    (422, [{"type": "missing", "loc": ["body", "x"]}], True),     # le contrat a changé d'un seul côté
    (422, [{"type": "too_long", "loc": ["body", "x"]}], False),   # saisie hors limites : pas de ping
    (422, "Permission inconnue", False),                            # refus voulu du bot
])
def test_a_rejected_call_is_reported_only_when_it_is_a_bug(monkeypatch, capture, status, detail, reported):
    real = httpx.AsyncClient
    answer = httpx.MockTransport(lambda request: httpx.Response(status, json={"detail": detail}))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=answer))
    asyncio.run(bot_client.bot_post("/automod/reload"))
    with pytest.raises(Exception):
        asyncio.run(admin._bot("post", "/automod/reload"))
    assert bool(capture.drain()) is reported
