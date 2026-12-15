"""Plusieurs workers uvicorn : caches de processus, alertes réservées une fois pour tous, session en cache 30 s."""
import asyncio
from datetime import datetime, timezone

import pytest

import bot_client
import health_watch
import shared_state
from error_reports import ErrorEvent, ReportPolicy, HOURLY_MAX
from middleware import auth_middleware

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


# ── Cache des appels : un seul calcul par clé ─────────────────────────────────

def test_simultaneous_misses_compute_once():
    calls = []

    async def load():
        calls.append(1)
        await asyncio.sleep(0.01)
        return {"n": len(calls)}

    async def main():
        return await asyncio.gather(*[bot_client.cached("k", 30, load) for _ in range(50)])

    results = asyncio.run(main())
    assert calls == [1] and all(r == {"n": 1} for r in results)


def test_a_cancelled_first_caller_does_not_cancel_the_others():
    async def load():
        await asyncio.sleep(0.02)
        return "valeur"

    async def main():
        first = asyncio.ensure_future(bot_client.cached("k", 30, load))
        await asyncio.sleep(0)
        second = asyncio.ensure_future(bot_client.cached("k", 30, load))
        await asyncio.sleep(0)
        first.cancel()
        return await second

    assert asyncio.run(main()) == "valeur"


def test_none_is_not_cached_and_errors_reach_every_waiter():
    calls = []

    async def silent():
        calls.append(1)
        return None

    async def broken():
        await asyncio.sleep(0.01)
        raise RuntimeError("bot")

    async def main():
        assert await bot_client.cached("vide", 30, silent) is None
        assert await bot_client.cached("vide", 30, silent) is None
        outcomes = await asyncio.gather(*[bot_client.cached("err", 30, broken) for _ in range(3)],
                                        return_exceptions=True)
        assert all(isinstance(o, RuntimeError) for o in outcomes)

    asyncio.run(main())
    assert len(calls) == 2


def test_cache_size_is_bounded(monkeypatch):
    monkeypatch.setattr(bot_client, "CACHE_MAX", 3)

    async def main():
        for i in range(10):
            await bot_client.cached(f"visiteur:{i}", 30, lambda i=i: _value(i))

    async def _value(i):
        return i

    asyncio.run(main())
    assert list(bot_client._cache) == ["visiteur:7", "visiteur:8", "visiteur:9"]


def test_public_leaderboard_is_read_once_per_parameters(client, fake_db):
    fake_db.on("FROM user_voice_data", [])
    for _ in range(3):
        assert client.get("/leaderboard/voice?page=1").status_code == 200
    client.get("/leaderboard/voice?page=2")
    fetches = [c for c in fake_db.calls if c[0] == "fetch"]
    assert len(fetches) == 2  # page 1 une fois, page 2 une fois


# ── Session : une lecture en base par jeton et par 30 s ──────────────────────

def test_session_is_read_once_then_served_from_cache(fake_db):
    fake_db.on('"sitePermissions"', {"discordId": "1", "isAdmin": False, "isRedacteur": False,
                                      "sitePermissions": []})

    async def main():
        for _ in range(5):
            assert (await auth_middleware._fetch_session("tok.sig"))["sub"] == "1"

    asyncio.run(main())
    assert len([c for c in fake_db.calls if "session" in c[1]]) == 1


def test_session_cache_is_bounded(fake_db, monkeypatch):
    monkeypatch.setattr(auth_middleware, "SESSION_CACHE_MAX", 2)

    async def main():
        for token in ("a", "b", "c"):
            await auth_middleware._fetch_session(token)

    asyncio.run(main())
    assert list(auth_middleware._sessions) == ["b", "c"]


# ── Alertes : réservées pour tous les workers ─────────────────────────────────

class SharedRedis:
    """Remplaçant de ``shared_state`` : ce que verraient tous les workers (sans délais d'expiration)."""

    def __init__(self):
        self.keys, self.counts = set(), {}

    async def claim(self, key, ttl_s):
        if key in self.keys:
            return False
        self.keys.add(key)
        return True

    async def release(self, key):
        self.keys.discard(key)

    async def count_in_window(self, key, window_s):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


@pytest.fixture
def shared(monkeypatch):
    fake = SharedRedis()
    for name in ("claim", "release", "count_in_window"):
        monkeypatch.setattr(shared_state, name, getattr(fake, name))
    return fake


@pytest.fixture
def webhook(monkeypatch):
    sent = []

    async def send(content="", **kw):
        sent.append(kw["kind"])
        return True

    async def admins(title, body):
        pass

    monkeypatch.setattr(health_watch, "send_webhook", send)
    monkeypatch.setattr(health_watch.push_jobs, "notify_admins", admins)
    monkeypatch.delenv("LOG_DIR", raising=False)
    return sent


def test_two_workers_send_one_alert_and_one_ping(shared, webhook):
    event = lambda: ErrorEvent("KeyError a.py:2", "clef", "trace")  # noqa: E731
    worker_a, worker_b = ReportPolicy(), ReportPolicy()
    asyncio.run(health_watch.report_errors([event()], worker_a, 0.0, NOW))
    asyncio.run(health_watch.report_errors([event()], worker_b, 0.0, NOW))
    assert webhook == ["crash"]


def test_ping_already_given_elsewhere_becomes_a_repeat(shared, webhook):
    shared.keys.add("alerts:ping:KeyError a.py:2")  # un autre worker a pingé aujourd'hui
    asyncio.run(health_watch.report_errors([ErrorEvent("KeyError a.py:2", "clef", "t")], ReportPolicy(), 0.0, NOW))
    assert webhook == ["crash_repeat"]


def test_failed_send_releases_the_reservation(shared, monkeypatch):
    async def down(content="", **kw):
        return False

    async def admins(title, body):
        pass

    monkeypatch.setattr(health_watch, "send_webhook", down)
    monkeypatch.setattr(health_watch.push_jobs, "notify_admins", admins)
    monkeypatch.delenv("LOG_DIR", raising=False)
    left = asyncio.run(health_watch.report_errors([ErrorEvent("s", "x", "t")], ReportPolicy(), 0.0, NOW))
    assert len(left) == 1 and shared.keys == set()


def test_hourly_cap_is_shared_by_all_workers(shared, webhook):
    for i in range(HOURLY_MAX + 3):
        asyncio.run(health_watch.report_errors([ErrorEvent(f"E{i} a.py:{i}", "x", "t")], ReportPolicy(), 0.0, NOW))
    assert webhook.count("crash") == HOURLY_MAX and webhook.count("crash_overflow") == 1


def test_without_redis_each_process_decides_alone(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)

    async def main():
        assert await shared_state.claim("x", 10) is True
        assert await shared_state.claim("x", 10) is True
        assert await shared_state.count_in_window("y", 10) == 0
        assert await shared_state.get_flag("bot_down") is None

    asyncio.run(main())


def test_unreachable_redis_never_blocks(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")  # port fermé
    monkeypatch.setattr(shared_state, "_client", None)

    async def main():
        try:
            assert await shared_state.claim("x", 10) is True  # repli : comme un processus seul
            assert await shared_state.get_flag("bot_down") is None
        finally:
            await shared_state.close()

    asyncio.run(main())


# ── Travail de fond : un seul worker, repris si son verrou tombe ──────────────

class FakeConn:
    def __init__(self, locked: bool, dies_after: int = 10**6):
        self.locked, self.checks, self.dies_after, self.closed = locked, 0, dies_after, False

    async def fetchval(self, sql, *args):
        if "pg_try_advisory_lock" in sql:
            return self.locked
        self.checks += 1
        if self.checks >= self.dies_after:
            raise ConnectionError("connexion perdue")
        return 1

    async def close(self, timeout=None):
        self.closed = True


def test_only_the_lock_holder_runs_the_background_work(monkeypatch):
    import leader
    started, stopped = [], []

    async def job():
        started.append(1)
        try:
            await asyncio.sleep(3600)
        finally:
            stopped.append(1)

    async def scenario(conn):
        async def connect():
            return conn
        monkeypatch.setattr(leader, "_connect", connect)
        monkeypatch.setattr(leader, "CHECK_S", 0.01)
        monkeypatch.setattr(leader, "RETRY_S", 3600)
        task = asyncio.ensure_future(leader.leader_loop([job]))
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario(FakeConn(locked=False)))
    assert started == [] and leader.is_leader is False

    lost = FakeConn(locked=True, dies_after=2)
    asyncio.run(scenario(lost))
    assert started == [1] and stopped == [1] and lost.closed and leader.is_leader is False
