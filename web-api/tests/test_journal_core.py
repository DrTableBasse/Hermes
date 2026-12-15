import asyncio
import json
import uuid

import asyncpg
import pytest
from asyncpg.exceptions._base import DataError as ClientDataError

import journal


@pytest.fixture(autouse=True)
def _clean():
    journal.reset()
    yield
    journal.reset()


def test_mask_nested():
    assert journal.mask({"a": 1, "Client_Secret": "x", "l": [{"api_key": "k"}]}) == \
        {"a": 1, "Client_Secret": "***", "l": [{"api_key": "***"}]}


def test_mask_does_not_mutate():
    src = {"password": "p", "n": {"token": "t"}}
    journal.mask(src)
    assert src == {"password": "p", "n": {"token": "t"}}


def test_mask_query():
    assert journal.mask_query("page=2&token=abc") == "page=2&token=***"
    assert journal.mask_query("") == ""


def test_body_truncated():
    b = journal.body_for_log("application/json", json.dumps({"t": "x" * 10000}).encode(), None)
    assert b["_tronque"] is True and len(json.dumps(b)) <= 4200


def test_body_truncated_quotes_still_bounded():
    b = journal.body_for_log("application/json", json.dumps({"t": '"' * 10000}).encode(), None)
    assert b["_tronque"] is True and len(json.dumps(b)) <= 4200


def test_body_json_masked():
    b = journal.body_for_log("application/json; charset=utf-8", b'{"a": 1, "password": "x"}', None)
    assert b == {"a": 1, "password": "***"}


def test_body_multipart():
    assert journal.body_for_log("multipart/form-data; boundary=z", b"...", 1234) == \
        {"_fichier": True, "content_type": "multipart/form-data", "taille": 1234}


def test_body_invalid_json():
    assert journal.body_for_log("application/json", b"\xff{", None) == {"_brut": "<illisible>"}
    assert journal.body_for_log("application/json", b"{nope", None) == {"_brut": "<illisible>"}


def test_changes_only_changed():
    assert journal.changes({"p": 1, "n": "a"}, {"p": 2, "n": "a"}) == {"avant": {"p": 1}, "après": {"p": 2}}
    assert journal.changes({"p": 1}, {"p": 1}) is None
    assert journal.changes({"token": "a"}, {"token": "b"}) == {"avant": {"token": "***"}, "après": {"token": "***"}}


def _row(i=0):
    return {"id": uuid.uuid4(), "method": "GET", "path": f"/p{i}", "route": "/p", "query": None,
            "status": 200, "duration_ms": 3, "user_id": None, "ip": "1.2.3.4",
            "user_agent": "ua", "body": None}


def test_queue_bounded():
    for i in range(10_001):
        journal.enqueue(_row(i))
    assert journal.queue_size() == 10_000
    assert journal.dropped_count() == 1


def test_flush_batches(fake_db):
    for i in range(5):
        journal.enqueue(_row(i))
    n = asyncio.run(journal.flush_once())
    assert n == 5
    calls = [c for c in fake_db.calls if c[0] == "executemany"]
    assert len(calls) == 1
    method, sql, (rows,) = calls[0]
    assert "INSERT INTO site_requests" in sql
    assert len(rows[0]) == 12
    assert journal.queue_size() == 0


def test_flush_empty_does_nothing(fake_db):
    assert asyncio.run(journal.flush_once()) == 0
    assert not fake_db.calls


def test_flush_failure_alerts_once(fake_db, monkeypatch):
    import health_watch
    sent = []

    async def emit(text, *a, **kw):
        sent.append(text)

    monkeypatch.setattr(health_watch, "_emit", emit)

    def boom(sql, *a):
        raise RuntimeError("db down")

    fake_db.on("INSERT INTO site_requests", boom)
    for _ in range(2):
        journal.enqueue(_row())
        assert asyncio.run(journal.flush_once()) == 0
    assert len(sent) == 1


def test_alert_again_after_15_min_with_count(monkeypatch):
    import health_watch
    sent = []

    async def emit(text, *a, **kw):
        sent.append(text)

    monkeypatch.setattr(health_watch, "_emit", emit)
    t = [1000.0]
    monkeypatch.setattr(journal, "_now", lambda: t[0])
    for _ in range(3):
        asyncio.run(journal.report_failure("requêtes"))
    t[0] += 901
    asyncio.run(journal.report_failure("requêtes"))
    assert len(sent) == 2
    assert " 3 " in sent[1]  # échecs depuis la dernière alerte


def test_one_alert_for_all_workers(monkeypatch):
    """Chaque worker a sa mémoire : l'alerte se réserve dans l'état partagé."""
    import health_watch
    import shared_state
    sent, claimed = [], {}
    t = [1000.0]

    async def emit(text, *a, **kw):
        sent.append(text)

    async def claim(key, ttl_s):
        if claimed.get(key, 0) > t[0]:
            return False
        claimed[key] = t[0] + ttl_s
        return True

    monkeypatch.setattr(health_watch, "_emit", emit)
    monkeypatch.setattr(shared_state, "claim", claim)
    monkeypatch.setattr(journal, "_now", lambda: t[0])
    for _ in range(4):
        journal.reset()  # un autre worker : mémoire neuve
        asyncio.run(journal.report_failure("requêtes"))
    assert len(sent) == 1
    t[0] += 901
    asyncio.run(journal.report_failure("requêtes"))
    assert len(sent) == 2
    assert " 2 " in sent[1]  # l'échec tu pendant la réservation reste compté


def test_flush_failure_names_the_error(fake_db, monkeypatch, caplog):
    """Un délai dépassé n'a pas de message : le type doit figurer dans le journal."""
    async def rep(source):
        pass

    def boom(sql, *a):
        raise asyncio.TimeoutError()

    monkeypatch.setattr(journal, "report_failure", rep)
    fake_db.on("INSERT INTO site_requests", boom)
    journal.enqueue(_row())
    asyncio.run(journal.flush_once())
    assert "TimeoutError" in caplog.text


def _outage(fake_db, monkeypatch, error):
    """Base en panne tant que ``state["down"]`` ; renvoie l'état, les alertes et l'horloge."""
    import health_watch
    state, sent, t = {"down": True}, [], [1000.0]

    async def emit(text, *a, **kw):
        sent.append(text)

    def insert(sql, *a):
        if state["down"]:
            raise error

    monkeypatch.setattr(health_watch, "_emit", emit)
    monkeypatch.setattr(journal, "_now", lambda: t[0])
    fake_db.on("INSERT INTO site_requests", insert)
    return state, sent, t


@pytest.mark.parametrize("error", [asyncio.TimeoutError(), ConnectionRefusedError(),
                                   asyncpg.TooManyConnectionsError("plein"),
                                   asyncpg.CannotConnectNowError("démarrage")])
def test_short_outage_loses_nothing_and_stays_silent(fake_db, monkeypatch, error):
    state, sent, t = _outage(fake_db, monkeypatch, error)
    for i in range(3):
        journal.enqueue(_row(i))
    before = journal.pending()
    assert asyncio.run(journal.flush_once()) == 0
    assert journal.pending() == before  # même ordre, mêmes identifiants, même heure
    assert all(r["occurred_at"] for r in before)
    t[0] += 60
    state["down"] = False
    assert asyncio.run(journal.flush_once()) == 3
    assert journal.queue_size() == 0 and sent == []
    sql = [c[1] for c in fake_db.calls if c[0] == "executemany"][-1]
    assert "ON CONFLICT (id) DO NOTHING" in sql  # un délai dépassé a pu aboutir quand même


@pytest.mark.parametrize("error", [ClientDataError("ligne invalide"), asyncpg.DataError("octet nul")])
def test_a_bad_row_never_blocks_the_queue(fake_db, monkeypatch, error):
    state, sent, t = _outage(fake_db, monkeypatch, error)
    journal.enqueue(_row())
    asyncio.run(journal.flush_once())
    assert journal.queue_size() == 0 and len(sent) == 1


def test_long_outage_alerts(fake_db, monkeypatch):
    state, sent, t = _outage(fake_db, monkeypatch, asyncio.TimeoutError())
    journal.enqueue(_row())
    asyncio.run(journal.flush_once())
    t[0] += journal.OUTAGE_ALERT_S - 1
    asyncio.run(journal.flush_once())
    assert sent == []
    t[0] += 1
    asyncio.run(journal.flush_once())
    assert len(sent) == 1 and journal.queue_size() == 1


def test_success_restarts_the_outage_clock(fake_db, monkeypatch):
    state, sent, t = _outage(fake_db, monkeypatch, asyncio.TimeoutError())
    for down in (True, False, True):
        state["down"] = down
        journal.enqueue(_row())
        asyncio.run(journal.flush_once())
        t[0] += journal.OUTAGE_ALERT_S
    assert sent == []


def test_requeue_respects_the_bound(fake_db, monkeypatch):
    monkeypatch.setattr(journal, "QUEUE_MAX", 3)
    for i in range(3):
        journal.enqueue(_row(i))

    def boom(sql, *a):
        journal.enqueue(_row(9))  # une requête arrive pendant l'écriture
        raise asyncio.TimeoutError()

    fake_db.on("INSERT INTO site_requests", boom)
    asyncio.run(journal.flush_once())
    assert journal.queue_size() == 3 and journal.dropped_count() == 1


def test_report_failure_never_raises(monkeypatch):
    import health_watch

    async def emit(*a, **kw):
        raise RuntimeError("webhook")

    monkeypatch.setattr(health_watch, "_emit", emit)
    asyncio.run(journal.report_failure("requêtes"))


def test_purge_once(fake_db):
    fake_db.on("DELETE FROM site_requests", "DELETE 7")
    assert asyncio.run(journal.purge_once()) == 7
    sql = [c for c in fake_db.calls if "DELETE FROM site_requests" in c[1]][0][1]
    assert "90 days" in sql


def test_log_carries_request_id(fake_db):
    from routes.admin import _log
    rid = uuid.uuid4()
    tok = journal.current.set({"request_id": rid, "user_id": 1})
    try:
        asyncio.run(_log("kick", 1, 2))
    finally:
        journal.current.reset(tok)
    args = [c for c in fake_db.calls if c[0] == "execute" and "INSERT INTO audit_events" in c[1]][0][2]
    assert rid in args and args[-1] is True


def test_log_without_holder_has_null_request_id(fake_db):
    from routes.admin import _log
    asyncio.run(_log("kick", 1, 2))
    sql, args = [(c[1], c[2]) for c in fake_db.calls if "INSERT INTO audit_events" in c[1]][0]
    assert "request_id" in sql and None in args[8:9]


def test_log_failure_reports(fake_db, monkeypatch):
    from routes.admin import _log
    seen = []

    async def rep(source):
        seen.append(source)

    monkeypatch.setattr(journal, "report_failure", rep)

    def boom(*a):
        raise RuntimeError("db down")

    fake_db.on("INSERT INTO audit_events", boom)

    async def run():
        await _log("ban", 1, 2)
        assert seen == []  # pas attendue dans la requête
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert seen == ["actions"]


def test_overflow_alerts_once_per_pass(monkeypatch):
    import health_watch
    sent = []

    async def emit(text, kind=None, **kw):
        sent.append((text, kind))

    monkeypatch.setattr(health_watch, "_emit", emit)
    monkeypatch.setattr(journal, "db", type("D", (), {"executemany": staticmethod(lambda *a: _ok())}))
    for i in range(10_003):
        journal.enqueue(_row(i))
    asyncio.run(journal.flush_once())
    assert len(sent) == 1 and sent[0][1] == "journal" and "3 requête" in sent[0][0]
    asyncio.run(journal.flush_once())
    assert len(sent) == 1


async def _ok():
    return None


def test_alert_uses_dedicated_kind(monkeypatch):
    import health_watch
    from alert_format import KIND_STYLE
    sent = []

    async def emit(text, kind=None, **kw):
        sent.append((kind, kw.get("fields")))

    monkeypatch.setattr(health_watch, "_emit", emit)
    asyncio.run(journal.report_failure("x"))
    assert sent[0][0] == "journal" and "journal" in KIND_STYLE and KIND_STYLE["journal"][1] is True
    assert "journal" in health_watch._TITLES and sent[0][1]


def test_body_deeply_nested_json():
    raw = b"[" * 100_000 + b"]" * 100_000
    assert journal.body_for_log("application/json", raw, None) == {"_brut": "<illisible>"}
