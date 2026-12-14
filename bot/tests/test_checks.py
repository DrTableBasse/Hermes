"""« Vérifier » : salons, rôles, salon d'essai, adresses et clés. Rien n'est écrit ni envoyé."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import checks, settings, test_channel  # noqa: E402
from utils.settings_registry import ROLE_LIST_KEYS, SETTINGS  # noqa: E402

# Réglages retirés de la page (remplacés par les règles de rôles ou la page Accès) : sans bouton.
SUPERSEDED = {"redacteur_role", "role_batman", "role_level_5", "role_level_10", "role_level_20", "role_level_50",
              "voice_hours_for_role", "bump_role", "bump_role_threshold"}


class Role:
    def __init__(self, rid, name, position=1, *, default=False, managed=False, **perms):
        self.id, self.name, self.position, self.managed, self._default = rid, name, position, managed, default
        self.permissions = discord.Permissions(**perms)

    def is_default(self):
        return self._default

    @property
    def mention(self):
        return f"<@&{self.id}>"

    def __ge__(self, other):
        return self.position >= other.position


class Category(discord.CategoryChannel):
    def __init__(self, cid, name, rights):  # noqa: D401 - pas d'appel au parent
        self.id, self.name, self._rights = cid, name, rights

    def permissions_for(self, target):
        return discord.Permissions(**{p: True for p in self._rights.get(target.id, ())})


class Member(SimpleNamespace):
    def __init__(self, mid, **kwargs):
        super().__init__(id=mid, **kwargs)

    def __hash__(self):
        return self.id


class Channel(discord.TextChannel):
    """Salon textuel factice : les droits sont donnés par cible."""

    def __init__(self, cid, name, rights, overwrites=None):  # noqa: D401 - pas d'appel au parent
        self.id, self.name, self._rights, self._over = cid, name, rights, overwrites or {}

    @property
    def overwrites(self):
        return self._over

    def permissions_for(self, target):
        return discord.Permissions(**{p: True for p in self._rights.get(target.id, ())})


EVERYONE = Role(1, "@everyone", 0, default=True)
BOT_ROLE = Role(2, "Hermes", 10, manage_roles=True)
ADMIN = Role(3, "Administration", 20, administrator=True)
MOD = Role(4, "Modération", 8)
MEMBER = Role(5, "Membre", 2)
HIGH = Role(6, "Fondateur", 30)
BOOSTER = Role(7, "Booster", 3, managed=True)


def guild(*channels, bot_roles=(BOT_ROLE,), me_perms=None):
    roles = [EVERYONE, BOT_ROLE, ADMIN, MOD, MEMBER, HIGH, BOOSTER]
    me = Member(99, roles=[EVERYONE, *bot_roles], top_role=BOT_ROLE,
                guild_permissions=BOT_ROLE.permissions if me_perms is None else me_perms)
    return SimpleNamespace(
        id=1000, me=me, roles=roles, default_role=EVERYONE, self_role=BOT_ROLE,
        get_role=lambda rid: next((r for r in roles if r.id == rid), None),
        get_channel=lambda cid: next((c for c in channels if c.id == cid), None))


class DB:
    def __init__(self, **values):
        self.values, self.panel, self.writes = values, None, []

    async def fetchval(self, sql, *args):
        if "bot_settings" in sql:
            return self.values.get(args[0])
        if "ticket_panels" in sql:
            return self.panel
        return self.values.get(sql.split()[1])

    async def fetchrow(self, sql, *args):
        return None

    async def fetch(self, sql, *args):
        return [{"key": k, "value": v} for k, v in self.values.items()]

    async def execute(self, sql, *args):
        self.writes.append(sql)


@pytest.fixture
def db(monkeypatch):
    fake = DB()
    monkeypatch.setattr(checks, "db_manager", fake)
    monkeypatch.setattr(settings, "_db", lambda: fake)
    monkeypatch.setattr(settings, "_cache", {})
    return fake


def check(g, target, bot=None):
    return asyncio.run(checks.run(bot, g, target))


def test_chaque_reglage_visible_a_un_controle():
    covered = set(checks.CHANNELS) | set(checks.ROLES) | set(checks.URLS) | set(checks.SPECIAL)
    wanted = {k for k, d in SETTINGS.items()
              if (d.kind in ("channel", "category", "role", "url") or k in ROLE_LIST_KEYS) and k not in SUPERSEDED}
    assert wanted - covered == set()


def test_salon_utilisable(db):
    db.values["welcome_channel"] = "50"
    g = guild(Channel(50, "accueil", {99: ("view_channel", "send_messages", "embed_links")}))
    assert check(g, "setting:welcome_channel") == {"status": "ok", "problems": [], "notes": []}
    assert db.writes == []


def test_droits_manquants_nommes(db):
    db.values["welcome_channel"] = "50"
    g = guild(Channel(50, "accueil", {99: ("view_channel", "send_messages")}))
    result = check(g, "setting:welcome_channel")
    assert result["status"] == "problems" and "Intégrer des liens" in result["problems"][0]


def test_salon_invisible_un_seul_droit_cite(db):
    db.values["welcome_channel"] = "50"
    problem = check(guild(Channel(50, "accueil", {})), "setting:welcome_channel")["problems"][0]
    assert "Voir le salon" in problem and "Envoyer" not in problem


def test_salon_disparu_et_vide(db):
    assert "ne sont pas annoncés" in check(guild(), "setting:welcome_channel")["problems"][0]
    db.values["welcome_channel"] = "404"
    assert "Introuvable" in check(guild(), "setting:welcome_channel")["problems"][0]


def test_panneau_ailleurs(db):
    db.values["ticket_panel_channel"] = "50"
    db.panel = 51
    g = guild(Channel(50, "contact", {}), Channel(51, "nous-contacter", {}))
    assert "#nous-contacter" in check(g, "setting:ticket_panel_channel")["problems"][0]
    db.panel = 50
    assert check(g, "setting:ticket_panel_channel")["status"] == "ok"


def test_role_non_donne_existence_seule(db):
    db.values["mod_role"] = "6"  # au-dessus d'Hermes : sans importance, il ne le donne pas
    assert check(guild(), "setting:mod_role")["status"] == "ok"
    db.values["mod_role"] = "404"
    assert check(guild(), "setting:mod_role")["status"] == "problems"


@pytest.mark.parametrize("role_id, mot", [(6, "sous celui d'Hermes"), (7, "géré"), (3, "pouvoirs")])
def test_role_donne(db, role_id, mot):
    db.values["birthday_role"] = str(role_id)
    assert any(mot in p for p in check(guild(), "setting:birthday_role")["problems"])


def test_role_d_anniversaire_vide(db):
    assert check(guild(), "setting:birthday_role")["status"] == "ok"
    sans = guild(me_perms=discord.Permissions.none())
    assert check(sans, "setting:birthday_role")["status"] == "problems"


def test_liste_de_roles(db):
    db.values["staff_roles"] = "4,404"
    assert check(guild(), "setting:staff_roles")["problems"] == ["Rôle introuvable sur Discord : 404."]


def _staff_channel(extra=None, overwrites=None):
    send = test_channel.SEND_PERMS
    rights = {99: send, 2: send, 3: send, 4: ("view_channel",)}
    rights.update(extra or {})
    return Channel(60, "essais-hermes", rights, overwrites)


def test_salon_d_essai_reserve_au_staff(db):
    db.values.update(test_channel="60", mod_role="4")
    assert check(guild(_staff_channel()), "setting:test_channel")["status"] == "ok"


@pytest.mark.parametrize("role_id, nom", [(1, "@everyone"), (5, "@Membre")])
def test_salon_d_essai_visible_hors_staff(db, role_id, nom):
    # @everyone réglé comme rôle du staff ne change rien : c'est toujours tout le monde.
    db.values.update(test_channel="60", mod_role="4", staff_roles="1")
    result = check(guild(_staff_channel({role_id: ("view_channel",)})), "setting:test_channel")
    assert result["status"] == "problems" and nom in result["problems"][0]


def test_acces_individuel_signale_sans_bloquer(db):
    db.values.update(test_channel="60", mod_role="4")
    member = Member(7, display_name="Zoé")
    channel = _staff_channel(overwrites={member: discord.PermissionOverwrite(view_channel=True)})
    result = check(guild(channel), "setting:test_channel")
    assert result["status"] == "ok" and result["notes"] == ["Accès donné en particulier à Zoé."]


def test_salon_d_essai_cree_prive(monkeypatch, db):
    created = {}

    async def create_text_channel(name, **kwargs):
        created.update(name=name, **kwargs)
        return SimpleNamespace(id=61, name=name)

    g = guild()
    g.channels, g.create_text_channel = [], create_text_channel
    asyncio.run(settings.ensure_channel(g, "test_channel"))
    overwrites = created["overwrites"]
    assert overwrites[EVERYONE].view_channel is False and overwrites[ADMIN].view_channel is True
    assert MEMBER not in overwrites


class Bot:
    def __init__(self, invite=None, error=None):
        self.invite, self.error = invite, error

    async def fetch_invite(self, url):
        if self.error:
            raise self.error
        return self.invite


def _http(status):
    return SimpleNamespace(status=status, reason="x")


def test_invitation(db):
    db.values["invite_url"] = "https://discord.gg/abc"
    good = SimpleNamespace(guild=SimpleNamespace(id=1000), expires_at=None)
    assert check(guild(), "setting:invite_url", Bot(good))["status"] == "ok"
    gone = discord.NotFound(_http(404), "x")
    assert "ne reconnaît pas" in check(guild(), "setting:invite_url", Bot(error=gone))["problems"][0]
    down = discord.HTTPException(_http(500), "x")
    assert check(guild(), "setting:invite_url", Bot(error=down))["status"] == "unreachable"
    other = SimpleNamespace(guild=SimpleNamespace(id=2), expires_at=None)
    assert "autre serveur" in check(guild(), "setting:invite_url", Bot(other))["problems"][0]


def test_vignette(db, monkeypatch):
    db.values["anime_thumbnail_url"] = "https://exemple.test/a.png"
    answers = iter([(200, "image/png"), (200, "text/html"), (404, "")])

    async def content_type(url):
        return next(answers)

    monkeypatch.setattr(checks.public_http, "content_type", content_type)
    assert [check(guild(), "setting:anime_thumbnail_url")["status"] for _ in range(3)] == ["ok", "problems", "problems"]


@pytest.mark.parametrize("status, expected", [(200, "ok"), (401, "problems"), (0, "unreachable"), (500, "unreachable")])
def test_cles_twitch(db, monkeypatch, status, expected):
    async def stored():
        return ("id", "secret-tres-secret")

    async def request(*args, **kwargs):
        return status, ""

    monkeypatch.setattr(checks.live_keys, "twitch", stored)
    monkeypatch.setattr(checks.live_alerts, "_request", request)
    result = check(guild(), "keys:twitch")
    assert result["status"] == expected and "secret-tres-secret" not in str(result)


def test_cle_youtube_limitee_a_une_autre_adresse(db, monkeypatch):
    async def stored():
        return "cle"

    async def request(*args, **kwargs):
        return 403, '{"error": {"details": [{"reason": "API_KEY_IP_ADDRESS_BLOCKED"}]}}'

    monkeypatch.setattr(checks.live_keys, "youtube", stored)
    monkeypatch.setattr(checks.live_alerts, "_request", request)
    assert "autre adresse" in check(guild(), "keys:youtube")["problems"][0]


def test_hors_registre(db):
    for target in checks.EXTRA:
        assert check(guild(), target)["status"] == "problems", target
    assert db.writes == []


def test_cible_inconnue(db):
    assert check(guild(), "setting:nimporte") is None and check(guild(), "autre:chose") is None


def test_autre_role_porte_par_hermes_n_est_pas_du_staff(db):
    db.values.update(test_channel="60", mod_role="4")
    g = guild(_staff_channel({5: ("view_channel",)}), bot_roles=(BOT_ROLE, MEMBER))
    assert "@Membre" in check(g, "setting:test_channel")["problems"][0]
    assert MEMBER not in test_channel.private_overwrites(g)


@pytest.mark.parametrize("key, absent, label", [
    ("ticket_category", "manage_messages", "Gérer les messages"),
    ("game_forums_category", "create_public_threads", "fils"),
])
def test_categorie_droits_poses_en_surcharges(db, key, absent, label):
    db.values[key] = "70"
    category = Category(70, "salons", {99: tuple(p for p in checks.CHANNELS[key][1] if p != absent)})
    problem = check(guild(category), f"setting:{key}")["problems"][0]
    assert label in problem


def test_chaque_droit_a_un_nom_francais():
    perms = {p for _, wanted, _ in checks.CHANNELS.values() for p in wanted} | set(checks.VOICE) | {"move_members"}
    assert sorted(p for p in perms if p not in checks.LABELS) == []


def test_mute_sans_rendre_muet(db, monkeypatch):
    mute = Role(8, "mute", 1)
    monkeypatch.setattr(checks.AutomodConfig, "from_row", lambda row: SimpleNamespace(mute_role_id=8))
    g = guild()
    g.get_role = lambda rid: mute if rid == 8 else None
    found = check(g, "automod:mute")
    assert any("Rendre muet" in p for p in found["problems"])
    assert any("par défaut, @mute" in n for n in found["notes"])


def test_panneau_jamais_publie(db):
    db.values["ticket_panel_channel"] = "50"
    assert "jamais été publié" in check(guild(Channel(50, "contact", {})), "setting:ticket_panel_channel")["problems"][0]


def test_invitation_avec_www(db):
    db.values["invite_url"] = "https://www.discord.gg/abc"
    asked = []

    class Recorder(Bot):
        async def fetch_invite(self, url):
            asked.append(url)
            return SimpleNamespace(guild=SimpleNamespace(id=1000), expires_at=None)

    assert check(guild(), "setting:invite_url", Recorder())["status"] == "ok" and asked == ["https://discord.gg/abc"]


# ── Fiches de streamers et phrase d'automod ──────────────────────────────────

state: dict = {}


def _source(db, monkeypatch, found=True, **values):
    source = {"platform": "twitch", "external_id": "login", "discord_channel_id": 50, "ping_role_id": None,
              "enabled": True, **values}

    async def fetchrow(sql, *args):
        return source if "live_sources" in sql else None

    async def keys():
        return ("a", "b")

    async def user(login):
        if isinstance(found, Exception):
            raise found
        return {"login": login} if found else None

    async def request(*args, **kwargs):
        return state["status"], state["body"]

    state.update(status=200, body="")
    db.fetchrow = fetchrow
    monkeypatch.setattr(checks.live_alerts, "_request", request)
    monkeypatch.setattr(checks.live_keys, "twitch", keys)
    monkeypatch.setattr(checks.live_alerts, "twitch_user", user)
    return guild(Channel(50, "lives", {99: checks.EMBED}))


def test_fiche_en_ordre_et_en_pause(db, monkeypatch):
    g = _source(db, monkeypatch, enabled=False)
    found = check(g, "stream:4")
    assert found["status"] == "ok" and "en pause" in found["notes"][0]
    assert db.writes == []


def test_fiche_chaine_introuvable_et_role_non_mentionnable(db, monkeypatch):
    g = _source(db, monkeypatch, found=False, ping_role_id=5)
    monkeypatch.setattr(MEMBER, "mentionable", False, raising=False)
    problems = check(g, "stream:4")["problems"]
    assert "pas mentionnable" in problems[0] and "introuvable" in problems[1]


def test_fiche_plateforme_muette(db, monkeypatch):
    g = _source(db, monkeypatch, found=checks.live_alerts.PlatformDown())
    assert check(g, "stream:4")["status"] == "unreachable"


def test_fiche_disparue_ou_identifiant_hors_limites(db):
    assert "n'existe plus" in check(guild(), "stream:4")["problems"][0]
    assert check(guild(), "stream:3000000000") is None


@pytest.mark.parametrize("text, count", [("salut", 0), ("@Zoé @Max @Zoé", 2), ("<@1> <@&2> <@!3>", 3),
                                         ("@everyone @here", 0), ("moi@exemple.test", 0),
                                         ("https://tiktok.com/@truc youtube.com/@chaine", 0),
                                         ("@Max @max. <@1> <@!1>", 2)])
def test_mentions_tapees(text, count):
    from utils.automod_rules import typed_mentions
    assert typed_mentions(text) == count


def test_phrase_route(monkeypatch):
    import api
    from fastapi.testclient import TestClient
    from utils import automod_store
    from utils.automod_rules import AutomodConfig

    state = {"config": AutomodConfig(blocked_words=("zut",))}

    async def load(guild_id):
        return state["config"]

    monkeypatch.setattr(automod_store, "load_config", load)
    monkeypatch.setattr(api, "BOT_API_TOKEN", "t")
    monkeypatch.setattr(api, "_get_guild", lambda: SimpleNamespace(id=1000))
    client, headers = TestClient(api.app), {"Authorization": "Bearer t"}

    def ask(content):
        return client.post("/automod/test-phrase", json={"content": content}, headers=headers).json()

    assert ask("oh ZUT !")["detail"] == "mot bloqué : zut"
    assert ask("bonjour")["deleted"] is False
    state["config"] = AutomodConfig(enabled=False, blocked_words=("zut",))
    assert "désactivé" in ask("zut")["notes"][0]


def test_fiche_cles_twitch_refusees(db, monkeypatch):
    g = _source(db, monkeypatch, found=checks.live_alerts.PlatformDown())
    state["status"] = 403
    assert "refuse les clés" in check(g, "stream:4")["problems"][0]


@pytest.mark.parametrize("status, body, expected", [
    (200, '<feed xmlns="http://www.w3.org/2005/Atom"><title>x</title></feed>', "ok"),
    (200, "<!DOCTYPE html><p>Avant de continuer</p>", "unreachable"),
    (404, "", "problems"),
    (500, "", "unreachable"),
])
def test_fiche_youtube(db, monkeypatch, status, body, expected):
    g = _source(db, monkeypatch, platform="youtube", external_id="UCx")
    state.update(status=status, body=body)
    assert check(g, "stream:4")["status"] == expected


def _forum(active=(), rights=(), archived=()):
    async def archived_threads(limit=None):
        for thread in archived:
            yield thread

    return SimpleNamespace(id=600, name="jeu", threads=list(active), archived_threads=archived_threads,
                           permissions_for=lambda t: discord.Permissions(**{p: True for p in rights}))


GAME = {"name": "Jeu", "discord_role_id": MEMBER.id, "forum_channel_id": 600, "provisioned": True,
        "archived": False, "active": True}


@pytest.mark.parametrize("row, forum_rights, status, mot", [
    (GAME, ("view_channel", "send_messages_in_threads", "embed_links", "mention_everyone"), "ok", ""),
    (GAME, ("view_channel",), "problems", "Il me manque des droits"),
    (GAME, ("view_channel", "send_messages_in_threads", "embed_links"), "problems", "ne notifierait personne"),
    ({**GAME, "discord_role_id": ADMIN.id}, ("view_channel", "send_messages_in_threads", "embed_links"),
     "problems", "ne convient pas"),
    ({**GAME, "forum_channel_id": 1}, (), "problems", "Forum introuvable"),
    ({**GAME, "provisioned": False}, (), "problems", "pas encore créés"),
    (None, (), "problems", "n'existe plus"),
])
def test_controle_d_un_jeu(db, monkeypatch, row, forum_rights, status, mot):
    async def fetchrow(sql, *args):
        return row

    monkeypatch.setattr(db, "fetchrow", fetchrow)
    for role in (MEMBER, ADMIN):
        monkeypatch.setattr(role, "mentionable", False, raising=False)
    forum = _forum([SimpleNamespace(name="Recherche Joueurs", locked=False, archived=False)], forum_rights)
    g = guild()
    g.forums = [forum]
    result = check(g, "game:jeu")
    assert result["status"] == status and mot in " ".join(result["problems"]), result


def test_route_d_un_jeu_a_tiret(db, monkeypatch):
    from fastapi.testclient import TestClient

    import api

    seen = []

    async def run(bot, g, target):
        seen.append(target)
        return checks.result()

    monkeypatch.setattr(checks, "run", run)
    monkeypatch.setattr(api, "BOT_API_TOKEN", "t")
    monkeypatch.setattr(api, "_get_guild", guild)
    monkeypatch.setattr(api, "_get_bot", lambda: None)
    response = TestClient(api.app).get("/checks/game:war-dogs", headers={"Authorization": "Bearer t"})
    assert response.status_code == 200 and seen == ["game:war-dogs"]


@pytest.mark.parametrize("archived, status, mot", [
    ([SimpleNamespace(name="Recherche Joueurs", locked=False, archived=True)], "ok", "est archivé"),
    ([SimpleNamespace(name="Recherche Joueurs", locked=True, archived=True)], "problems", "verrouillé"),
    ([SimpleNamespace(name="Autre sujet", locked=False, archived=True)], "problems", "ne marche nulle part"),
])
def test_sujet_de_recherche_de_joueurs_archive_ou_absent(db, monkeypatch, archived, status, mot):
    async def fetchrow(sql, *args):
        return GAME

    monkeypatch.setattr(db, "fetchrow", fetchrow)
    monkeypatch.setattr(MEMBER, "mentionable", False, raising=False)
    g = guild()
    g.forums = [_forum(rights=("view_channel", "send_messages_in_threads", "embed_links", "mention_everyone"),
                       archived=archived)]
    result = check(g, "game:jeu")
    assert result["status"] == status and mot in " ".join(result["problems"] + result["notes"]), result
