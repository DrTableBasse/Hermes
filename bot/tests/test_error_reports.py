"""Capture des erreurs et anti-bruit (module pur, copié à l'identique dans web-api)."""
import logging
import pathlib
import sys

from utils.error_reports import ErrorCapture, ReportPolicy, install, signature_of

ROOT = str(pathlib.Path(__file__).resolve().parents[1])


def record(message="", name="x", exc=None, **extra):
    info = None
    if exc is not None:
        try:
            raise exc
        except type(exc):
            info = sys.exc_info()
    r = logging.LogRecord(name, logging.ERROR, __file__, 12, message, (), info)
    r.__dict__.update(extra)
    return r


def test_signature_ignores_message():
    first, second = (signature_of(record(exc=ValueError(f"id {i}")), ROOT) for i in (1, 2))
    assert first == second and first.startswith("ValueError tests/test_error_reports.py:")


def test_signature_without_exception_and_override():
    assert signature_of(record("a", name="cogs.x"), ROOT) == "cogs.x tests/test_error_reports.py:12"
    assert signature_of(record("a", signature="bot sans réponse GET /x"), ROOT) == "bot sans réponse GET /x"


def test_capture_keeps_trace_and_summary():
    capture = ErrorCapture(ROOT)
    capture.handle(record("Échec", exc=KeyError("clef")))
    [event] = capture.drain()
    assert "Traceback" in event.trace and "clef" in event.summary and capture.drain() == []


def test_first_occurrence_pings_then_repeats_are_grouped():
    policy = ReportPolicy()
    assert policy.decide("a", 0).kind == "crash"
    assert policy.decide("a", 10).kind is None
    again = policy.decide("a", 3601)
    assert (again.kind, again.count) == ("crash_repeat", 2)


def test_ping_again_after_a_day():
    policy = ReportPolicy()
    policy.decide("a", 0)
    assert policy.decide("a", 86401).kind == "crash"


def test_hourly_cap():
    policy = ReportPolicy()
    assert [policy.decide(str(i), i).kind for i in range(10)] == ["crash"] * 10
    assert policy.decide("10", 11).kind == "crash_overflow"
    assert policy.decide("11", 12).kind is None
    assert policy.decide("10", 3700).kind == "crash"


def test_queue_is_bounded():
    capture = ErrorCapture(ROOT)
    for i in range(10_000):
        capture.handle(record(str(i)))
    assert len(capture.drain()) == 100


def test_alert_senders_and_discord_reconnects_are_ignored():
    capture = ErrorCapture(ROOT)
    for name in ("utils.health_alerts", "health_watch", "discord_webhook"):
        capture.handle(record("x", name=name))
    capture.handle(record("Attempting a reconnect in 5s", name="discord.client"))
    assert capture.drain() == []


def test_install_captures_once_even_on_nested_loggers():
    capture = ErrorCapture(ROOT)
    install(capture)
    install(capture)
    try:
        logging.getLogger("uvicorn.error").error("une fois")
        logging.getLogger("autre").error("aussi")
        assert [e.summary for e in capture.drain()] == ["une fois", "aussi"]
    finally:
        for name in ("", "uvicorn", "uvicorn.error"):
            logging.getLogger(name).removeHandler(capture)


def test_copie_identique_dans_web_api():
    bot = pathlib.Path(ROOT) / "utils" / "error_reports.py"
    api = pathlib.Path(ROOT).parent / "web-api" / "error_reports.py"
    assert bot.read_text(encoding="utf-8") == api.read_text(encoding="utf-8")


def test_overflow_is_told_once_per_hour_even_when_slots_free_up():
    policy = ReportPolicy()
    for i in range(10):
        policy.decide(str(i), i * 300)  # un envoi toutes les 5 minutes
    assert policy.decide("a", 2800).kind == "crash_overflow"
    assert policy.decide("b", 3601).kind == "crash"  # une place s'est libérée
    assert policy.decide("c", 3602).kind is None


def test_undo_lets_an_unsent_alert_ping_again():
    policy = ReportPolicy()
    policy.decide("a", 0)
    policy.undo("a")
    again = policy.decide("a", 15)
    assert (again.kind, again.count) == ("crash", 1)


def test_requeue_gives_up_after_a_while():
    capture = ErrorCapture(ROOT)
    capture.handle(record("x"))
    events = capture.drain()
    for _ in range(20):
        capture.requeue(events)
        events = capture.drain()
        assert len(events) == 1
    capture.requeue(events)
    assert capture.drain() == []


def test_a_flood_of_one_error_does_not_evict_the_others():
    capture = ErrorCapture(".", maxsize=3)
    for signature in ("rare", "bruit", "bruit", "bruit", "bruit", "autre"):
        capture.emit(logging.makeLogRecord({"levelno": logging.ERROR, "msg": "x", "signature": signature}))
    assert [e.signature for e in capture.drain()] == ["rare", "bruit", "autre"]
