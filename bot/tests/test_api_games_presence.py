"""API interne : jeux dont un membre détient le rôle, et présence par jeu (Qui joue ce soir)."""
import os
import sys
import types
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

try:
    import prometheus_client  # noqa: F401
    import api  # noqa: E402
except ImportError:
    _stub = types.ModuleType("prometheus_client")
    _stub.CONTENT_TYPE_LATEST = "text/plain"
    _stub.generate_latest = lambda *a, **k: b""
    sys.modules["prometheus_client"] = _stub
    try:
        import api  # noqa: E402
    finally:
        del sys.modules["prometheus_client"]

TOKEN = "jeton-de-test"


def _game(key, role_id, *, provisioned=True, archived=False):
    return SimpleNamespace(key=key, role_id=role_id, provisioned=provisioned, archived=archived)


DBD = SimpleNamespace(id=100)
LOL = SimpleNamespace(id=200)
EVERYONE = SimpleNamespace(id=1)


def _member(mid, roles, *, status=discord.Status.online, bot=False):
    return SimpleNamespace(id=mid, roles=[EVERYONE, *roles], status=status, bot=bot)


class FakeGuild:
    owner_id = 999

    def __init__(self, members):
        self.members = members
        self._by_id = {m.id: m for m in members}

    def get_member(self, user_id):
        return self._by_id.get(user_id)

    def get_role(self, role_id):
        return {100: DBD, 200: LOL}.get(role_id)

    async def fetch_member(self, user_id):
        raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Member")


class FakeManager:
    loaded = True

    def __init__(self):
        self.games = {
            "dbd": _game("dbd", 100),
            "lol": _game("lol", 200),
            "mine": _game("mine", None),                       # aucun rôle configuré
            "old": _game("old", 100, archived=True),           # archivé : ignoré
        }


@pytest.fixture
def http(monkeypatch):
    members = [
        _member(1, [DBD]),
        _member(2, [DBD], status=discord.Status.idle),
        _member(3, [DBD], status=discord.Status.offline),
        _member(4, [DBD, LOL]),
        _member(5, [LOL], bot=True),                           # un bot n'est jamais compté
        _member(6, []),
    ]
    guild = FakeGuild(members)
    monkeypatch.setattr(api, "BOT_API_TOKEN", TOKEN)
    monkeypatch.setattr(api, "_get_guild", lambda: guild)
    monkeypatch.setattr(api, "_game_manager", lambda: FakeManager())
    client = TestClient(api.app)
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    return client


def test_jeux_d_un_membre_selon_ses_roles(http):
    assert http.get("/discord/members/4/games").json() == {"games": ["dbd", "lol"]}
    assert http.get("/discord/members/1/games").json() == {"games": ["dbd"]}


def test_membre_sans_rôle_de_jeu_n_a_aucun_jeu(http):
    assert http.get("/discord/members/6/games").json() == {"games": []}


def test_jeu_sans_rôle_ou_archivé_n_apparait_jamais(http):
    games = http.get("/discord/members/4/games").json()["games"]
    assert "mine" not in games and "old" not in games


def test_membre_inconnu_donne_404(http):
    r = http.get("/discord/members/123/games")
    assert r.status_code == 404 and r.json()["detail"] == "Member not found"


def test_presence_compte_membres_et_en_ligne_sans_les_bots(http):
    body = http.get("/discord/games/presence").json()
    assert body == {"games": [
        {"key": "dbd", "members": 4, "online": 3},    # 1 en ligne, 2 absent, 4 en ligne ; 3 hors ligne
        {"key": "lol", "members": 1, "online": 1},    # le bot 5 est exclu
    ]}


def test_routes_exigent_le_jeton(http):
    for path in ("/discord/members/4/games", "/discord/games/presence"):
        assert http.get(path, headers={"Authorization": "Bearer faux"}).status_code == 401
