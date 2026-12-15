"""Export RGPD : route GET /me/export (session, en-têtes, limites)."""
import asyncio

import pytest
from fastapi import HTTPException

from routes import me_export

USER = {"sub": "1"}


@pytest.fixture(autouse=True)
def _limits():
    me_export.reset_limits()
    yield
    me_export.reset_limits()


@pytest.fixture
def built(monkeypatch):
    calls = []

    async def fake(discord_id, now):
        calls.append(discord_id)
        return b"PK-archive"

    monkeypatch.setattr(me_export, "build_export", fake)
    return calls


def test_sans_session(client, built):
    assert client.get("/me/export").status_code == 401
    assert built == []


def test_archive_et_en_tetes(member_session, built):
    response = member_session.get("/me/export")
    assert response.status_code == 200
    assert response.content == b"PK-archive"
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith('attachment; filename="mes-donnees-')
    assert response.headers["content-disposition"].endswith('.zip"')


def test_identite_de_la_session_seulement(member_session, built):
    assert member_session.get("/me/export?user_id=999").status_code == 200
    assert built == [1]


def test_trois_par_jour(member_session, built):
    for _ in range(3):
        assert member_session.get("/me/export").status_code == 200
    response = member_session.get("/me/export")
    assert response.status_code == 429
    assert response.json()["detail"] == "Limite de 3 exports par 24 h atteinte."


def test_limite_glissante(monkeypatch, built):
    now = [1000.0]
    monkeypatch.setattr(me_export.time, "monotonic", lambda: now[0])

    async def scenario():
        for _ in range(3):
            await me_export.export_me(user=USER)
        now[0] += 24 * 3600 + 1
        await me_export.export_me(user=USER)

    asyncio.run(scenario())
    assert len(built) == 4


async def test_un_echec_ne_compte_pas(monkeypatch):
    async def boom(*_):
        raise RuntimeError("base en panne")

    monkeypatch.setattr(me_export, "build_export", boom)
    for _ in range(5):
        with pytest.raises(RuntimeError):
            await me_export.export_me(user=USER)


async def test_un_seul_a_la_fois(monkeypatch):
    release = asyncio.Event()

    async def slow(*_):
        await release.wait()
        return b"x"

    monkeypatch.setattr(me_export, "build_export", slow)
    first = asyncio.create_task(me_export.export_me(user=USER))
    await asyncio.sleep(0)
    with pytest.raises(HTTPException) as refused:
        await me_export.export_me(user=USER)
    assert (refused.value.status_code, refused.value.detail) == (409, "Un export est déjà en préparation.")
    release.set()
    assert (await first).status_code == 200


async def test_delai_depasse_puis_libere(monkeypatch):
    async def endless(*_):
        await asyncio.sleep(60)

    monkeypatch.setattr(me_export, "build_export", endless)
    monkeypatch.setattr(me_export, "TIMEOUT_S", 0.01)
    for _ in range(2):  # le second n'est pas bloqué en 409
        with pytest.raises(HTTPException) as refused:
            await me_export.export_me(user=USER)
        assert refused.value.status_code == 504
        assert refused.value.detail == "La préparation a pris trop de temps."


def test_plafond_global(member_session, built):
    me_export._running.update({"a", "b"})
    assert member_session.get("/me/export").status_code == 503


# ── Plusieurs workers : quotas communs, dans Redis ────────────────────────────

class SharedQuotaStore:
    """Ce que verraient tous les workers dans Redis (sans échéances)."""

    def __init__(self, broken=False):
        self.keys, self.done, self.broken = set(), {}, broken

    def client(self):
        return object()

    async def claim_strict(self, key, ttl_s):
        if self.broken:
            raise ConnectionError("redis")
        if key in self.keys:
            return False
        self.keys.add(key)
        return True

    async def release(self, key):
        self.keys.discard(key)

    async def window_count(self, key, window_s, now):
        return len(self.done.get(key, []))

    async def window_add(self, key, window_s, now):
        self.done.setdefault(key, []).append(now)


def _use(monkeypatch, store):
    for name in ("client", "claim_strict", "release", "window_count", "window_add"):
        monkeypatch.setattr(me_export.shared_state, name, getattr(store, name))


def test_quota_commun_a_tous_les_workers(monkeypatch, member_session, built):
    store = SharedQuotaStore()
    _use(monkeypatch, store)
    codes = [member_session.get("/me/export").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429] and store.keys == set()


def test_un_export_en_cours_ailleurs_refuse_le_second(monkeypatch, member_session, built):
    store = SharedQuotaStore()
    store.keys.add("export:running:1")  # un autre worker prépare déjà l'export de ce membre
    _use(monkeypatch, store)
    assert member_session.get("/me/export").status_code == 409
    assert "export:running:1" in store.keys and built == []


def test_redis_en_panne_refuse_sans_accorder(monkeypatch, member_session, built):
    _use(monkeypatch, SharedQuotaStore(broken=True))
    assert member_session.get("/me/export").status_code == 503 and built == []
