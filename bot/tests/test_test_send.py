"""« Envoyer un essai » : même rendu, aucune mention, aucun composant actif, aucune écriture."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

import api  # noqa: E402
from utils import checks, settings, test_send  # noqa: E402
from utils.ticket_types import TicketType  # noqa: E402
from tests.test_checks import MEMBER, Member, _staff_channel, guild  # noqa: E402

SOURCE = {"id": 4, "platform": "twitch", "display_name": "Chaine_Test", "external_id": "login_reel", "message": "{streamer} joue à {jeu} {lien}",
          "ping_role_id": 5}
PANEL = {"title": "Nous contacter", "description": "Choisis.", "color": None, "footer": "Pied"}


GAME = {"key": "dbd", "name": "Dead by Daylight", "color": "#ED4245", "position": 1, "discord_role_id": MEMBER.id,
        "forum_channel_id": 600, "emoji": None, "command_name": "dbd", "lfg_cooldown": 3600, "provisioned": True,
        "archived": False}


class DB:
    def __init__(self):
        self.values = {"test_channel": "60", "mod_role": "4"}
        self.rows = {"live_sources": SOURCE, "ticket_panels": PANEL, "site_games": GAME}
        self.writes = []

    async def fetchval(self, sql, key):
        return self.values.get(key)

    async def fetchrow(self, sql, *args):
        return next((row for table, row in self.rows.items() if table in sql), None)

    async def fetch(self, sql, *args):
        return [{"key": k, "value": v} for k, v in self.values.items()]

    async def execute(self, sql, *args):
        self.writes.append(sql)


@pytest.fixture
def db(monkeypatch):
    fake = DB()
    monkeypatch.setattr(test_send, "db_manager", fake)
    monkeypatch.setattr(settings, "_db", lambda: fake)
    monkeypatch.setattr(settings, "_cache", {})

    async def types(guild_id):
        return [TicketType(id=1, slug="bug", label="Bug", emoji="🐛", description="Un bug",
                           prefix="bug", position=1, enabled=True, fields=[])]

    monkeypatch.setattr(test_send, "load_types", types)
    return fake


def server(channel=None):
    channel = channel or _staff_channel()
    channel.sent = []

    async def send(content=None, **kwargs):
        channel.sent.append((content, kwargs))

    channel.send = send
    g = guild(channel)
    actor = Member(7, mention="<@7>", display_name="Zoé", guild=g,
                   display_avatar=SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"))
    actor.avatar, actor.default_avatar = None, actor.display_avatar  # champs lus par le journal des commandes
    g.me.display_avatar = actor.display_avatar
    g.member_count, g.get_member = 12, lambda uid: actor if uid == 7 else None
    return g, channel


def send(g, target):
    return asyncio.run(test_send.send(g, target, 7))


@pytest.mark.parametrize("target", [*test_send.TARGETS, "stream:4", "game:dbd"])
def test_chaque_cible_sans_mention_ni_composant_actif_ni_ecriture(db, target):
    g, channel = server()
    expected = {"status": "ok", "message": "Essai envoyé dans #essais-hermes."}
    if target == "stream:4":
        expected["name"] = "Chaine_Test"
    if target == "game:dbd":
        expected["name"] = "Dead by Daylight"
    assert send(g, target) == expected
    [(content, kwargs)] = channel.sent
    assert content.startswith("🧪 **Essai**")
    allowed = kwargs["allowed_mentions"]
    assert (allowed.everyone, allowed.users, allowed.roles, allowed.replied_user) == (False, False, False, False)
    view = kwargs.get("view")
    if view is not None:
        assert view.is_finished()
        assert all(item.disabled and item.custom_id.startswith("essai:") for item in view.children)
    assert db.writes == []


def test_message_de_la_fiche_et_role(db):
    g, channel = server()
    send(g, "stream:4")
    content = channel.sent[0][0]
    assert MEMBER.mention in content  # montré comme en vrai ; AllowedMentions.none() l'empêche de sonner
    assert "Chaine\\_Test joue à Jeu d'exemple <https://twitch.tv/login_reel>" in content


def test_fiche_disparue(db):
    db.rows.pop("live_sources")
    g, channel = server()
    assert send(g, "stream:4")["status"] == "refused" and channel.sent == []


@pytest.mark.parametrize("value, mot", [(None, "pas réglé"), ("404", "pas réglé")])
def test_sans_salon_d_essai(db, value, mot):
    db.values["test_channel"] = value
    g, channel = server()
    found = send(g, "welcome")
    assert found["status"] == "refused" and mot in found["message"] and channel.sent == []
    assert asyncio.run(test_send.status(g))["ready"] is False


def test_salon_visible_hors_staff_rien_ne_part(db):
    g, channel = server(_staff_channel({1: ("view_channel",)}))
    assert "réservé au staff" in send(g, "welcome")["message"] and channel.sent == []


def test_etat_pret(db):
    g, _ = server()
    assert asyncio.run(test_send.status(g)) == {"ready": True, "reason": None, "channel": "essais-hermes"}


def test_discord_refuse(db):
    g, channel = server()

    async def boom(*args, **kwargs):
        raise discord.Forbidden(SimpleNamespace(status=403, reason="x"), "x")

    channel.send = boom
    assert send(g, "welcome")["status"] == "failed"


@pytest.mark.parametrize("target", ["autre", "stream", "stream:x", "stream:3000000000"])
def test_cible_inconnue(db, target):
    g, channel = server()
    assert send(g, target) is None and channel.sent == []


def test_route(db, monkeypatch):
    from fastapi.testclient import TestClient
    g, channel = server()
    monkeypatch.setattr(api, "BOT_API_TOKEN", "t")
    monkeypatch.setattr(api, "_get_guild", lambda: g)
    client, headers = TestClient(api.app), {"Authorization": "Bearer t"}
    assert client.post("/tests/welcome", json={"actor_id": "7"}, headers=headers).json()["status"] == "ok"
    assert client.get("/tests/status", headers=headers).json()["ready"] is True
    assert client.post("/tests/autre", json={"actor_id": "7"}, headers=headers).status_code == 404
    # Les clés de jeu admettent le tiret : la route ne doit pas les refuser.
    assert client.post("/tests/game:war-dogs", json={"actor_id": "7"}, headers=headers).json()["status"] == "ok"


def test_les_composants_ressemblent_aux_vrais(db):
    g, channel = server()
    send(g, "suggestion")
    send(g, "ticket_panel")
    up, down = channel.sent[0][1]["view"].children
    assert (str(up.emoji), up.style, down.style) == ("👍", discord.ButtonStyle.success, discord.ButtonStyle.danger)
    assert channel.sent[1][1]["view"].children[0].placeholder == "Choisis un type de ticket…"


def test_chaque_reglage_de_salon_a_un_essai_ou_sa_raison():
    """Règle du propriétaire : toute fonctionnalité configurable se teste."""
    declared = set(test_send.SETTING_TESTS) | set(test_send.NOTHING_TO_SEND)
    assert declared == set(checks.CHANNELS)
    assert not set(test_send.SETTING_TESTS) & set(test_send.NOTHING_TO_SEND)
    assert all(t in test_send.TARGETS for targets in test_send.SETTING_TESTS.values() for t in targets)
