"""Branchement de la capture : API interne, envoi dans Discord."""
import asyncio
import pathlib
from datetime import datetime, timezone
from types import SimpleNamespace

import aiohttp
import uvicorn
from fastapi import FastAPI

from utils import health_alerts, settings
from utils.error_reports import ErrorCapture, ErrorEvent, ReportPolicy, install

ROOT = str(pathlib.Path(__file__).resolve().parents[1])
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
TOKEN = "MTA" + "x" * 23 + ".Gabcde." + "y" * 30  # forme d'un jeton, sans valeur


def channel(monkeypatch, send):
    async def configured(guild, key):
        return SimpleNamespace(send=send) if key == "alert_channel" else None
    monkeypatch.setattr(settings, "configured_channel", configured)


def test_internal_api_exception_is_captured():
    app = FastAPI()

    @app.get("/boum")
    async def boum():
        raise LookupError("interne")

    capture = ErrorCapture(ROOT)

    async def scenario():
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
        install(capture)  # après Config, comme dans main()
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with aiohttp.ClientSession() as session:
            async with session.get(f"http://127.0.0.1:{port}/boum") as response:
                assert response.status == 500
        server.should_exit = True
        await task

    asyncio.run(scenario())
    assert [e.signature.split(" ")[0] for e in capture.drain()] == ["LookupError"]


def test_report_sends_trace_redacted_and_groups(monkeypatch):
    sent = []

    async def send(content=None, **kw):
        sent.append((content, kw, kw["file"].fp.read().decode() if "file" in kw else ""))

    channel(monkeypatch, send)
    monkeypatch.setenv("ALERT_PING_USER_ID", "123456789012345678")
    monkeypatch.delenv("LOG_DIR", raising=False)
    event = ErrorEvent("ValueError a.py:1", "mauvaise valeur", f"Traceback\nValueError {TOKEN}")

    async def scenario():
        await health_alerts.report_errors(SimpleNamespace(), [event, event], ReportPolicy(), 0.0, NOW)

    asyncio.run(scenario())
    [(content, kw, text)] = sent
    assert content == "<@123456789012345678>"
    assert "Traceback" in text and TOKEN not in text
    fields = {f.name: f.value for f in kw["embed"].fields}
    assert fields["Erreur"] == "ValueError a.py:1" and fields["Service"] == "bot"


def test_failed_send_does_not_loop(monkeypatch):
    async def send(*a, **kw):
        raise RuntimeError("salon supprimé")

    channel(monkeypatch, send)
    capture = ErrorCapture(ROOT)
    install(capture)
    try:
        asyncio.run(health_alerts.report_errors(
            SimpleNamespace(), [ErrorEvent("s", "m", "t")], ReportPolicy(), 0.0, NOW))
        assert capture.drain() == []
    finally:
        import logging
        for name in ("", "uvicorn", "uvicorn.error"):
            logging.getLogger(name).removeHandler(capture)


def test_unsent_alert_is_returned_and_pings_on_retry(monkeypatch):
    attempts = []

    async def send(content=None, **kw):
        attempts.append(content)
        if len(attempts) <= 2:  # avec fichier puis sans
            raise RuntimeError("Discord en panne")

    channel(monkeypatch, send)
    monkeypatch.setenv("ALERT_PING_USER_ID", "123456789012345678")
    monkeypatch.delenv("LOG_DIR", raising=False)
    policy, event = ReportPolicy(), ErrorEvent("s", f"jeton {TOKEN}", "t")

    left = asyncio.run(health_alerts.report_errors(SimpleNamespace(), [event], policy, 0.0, NOW))
    assert left == [event]
    assert asyncio.run(health_alerts.report_errors(SimpleNamespace(), left, policy, 15.0, NOW)) == []
    assert attempts[-1] == "<@123456789012345678>"
