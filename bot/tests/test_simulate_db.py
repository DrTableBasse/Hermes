"""Simulations sur une vraie base jetable : les règles répondent, et la base reste identique.

Lancé par ``sh ci/test-simulations.sh`` (variable ``SIMULATION_DB``) ; sauté ailleurs.
"""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import command_permissions, shop, simulate  # noqa: E402
from utils.command_manager import CACHE, command_enabled  # noqa: E402
from utils.database import db_manager  # noqa: E402

pytestmark = pytest.mark.skipif(not os.getenv("SIMULATION_DB"), reason="sans base jetable (ci/test-simulations.sh)")

USER = 111111111111111111
TABLES = ("wallets", "wafi_ledger", "shop_purchases", "shop_items", "user_quest_progress", "quest_payouts",
          "weekly_quests", "user_voice_data", "command_status", "voice_rentals", "ticket_types", "tickets",
          "ticket_panels", "community_events", "community_event_config", "automod_cases", "automod_logs",
          "automod_config", "ad_config", "ad_requests", "suggestions")


class Role:
    def __init__(self, role_id, name="Rôle d'essai"):
        self.id, self.name, self.managed, self.permissions = role_id, name, False, discord.Permissions.none()

    def is_assignable(self):
        return True


async def snapshot():
    return {t: await db_manager.fetch(f"SELECT * FROM {t} ORDER BY 1") for t in TABLES}


def server(roles=(), manage=True):
    sold = Role(500)
    member = SimpleNamespace(id=USER, bot=False, roles=list(roles), guild_permissions=discord.Permissions.none())
    guild = SimpleNamespace(id=1, owner_id=2, channels=[], get_role=lambda i: sold if i == 500 else None,
                            get_member=lambda i: member if i == USER else None, get_channel=lambda i: None)
    member.guild = guild
    guild.me = SimpleNamespace(guild_permissions=discord.Permissions(manage_roles=manage, manage_channels=manage))
    return guild


async def seed(balance):
    for table in TABLES:
        await db_manager.execute(f"TRUNCATE {table} CASCADE")
    await db_manager.execute("INSERT INTO user_voice_data (user_id, username) VALUES ($1, 'essai')", USER)
    await db_manager.execute("INSERT INTO wallets (user_id, balance) VALUES ($1, $2)", USER, balance)
    item = await db_manager.fetchval("INSERT INTO shop_items (kind, name, price, role_id, enabled) "
                                     "VALUES ('role', 'Rôle', 100, 500, TRUE) RETURNING id")
    quest = await db_manager.fetchval(
        "INSERT INTO weekly_quests (title, quest_type, target_value, xp_reward, week_start, week_end) "
        "VALUES ('Q', 'messages', 10, 50, CURRENT_DATE, CURRENT_DATE + 7) RETURNING id")
    return str(item), str(quest)


def run(scenario):
    async def wrapped():
        try:
            return await scenario()
        finally:
            await db_manager.close()
            db_manager._pool = None

    return asyncio.run(wrapped())


def texts(result):
    return " | ".join(line["text"] for line in result["lines"])


def test_achat_accepte_sans_rien_ecrire():
    async def scenario():
        item, _ = await seed(250)
        before = await snapshot()
        result = await simulate.run(None, server(), "purchase", USER, item)
        assert result["allowed"], texts(result)
        assert "Il resterait 150" in texts(result)
        assert await snapshot() == before

    run(scenario)


def test_achat_refuse_faute_de_pieces_sans_rien_ecrire():
    async def scenario():
        item, _ = await seed(10)
        before = await snapshot()
        result = await simulate.run(None, server(), "purchase", USER, item)
        assert not result["allowed"] and "pas assez" in texts(result)
        assert await snapshot() == before

    run(scenario)


def test_solde_infini_sans_marquer_le_portefeuille():
    async def scenario():
        item, _ = await seed(0)
        before = await snapshot()
        result = await simulate.run(None, server([Role(shop.INFINITE_ROLE_ID)]), "purchase", USER, item)
        assert result["allowed"] and "gratuit" in texts(result)
        assert await snapshot() == before

    run(scenario)


def test_quete_paie_xp_et_pieces_sans_rien_ecrire():
    async def scenario():
        _, quest = await seed(0)
        before = await snapshot()
        result = await simulate.run(None, server(), "quest", USER, quest)
        assert result["allowed"], texts(result)
        assert "XP versée : 50" in texts(result) and "WafiPièces versées : " in texts(result)
        assert await snapshot() == before

    run(scenario)


def test_quete_deja_payee():
    async def scenario():
        _, quest = await seed(0)
        await db_manager.execute("INSERT INTO user_quest_progress (user_id, quest_id, completed, xp_claimed) "
                                 "VALUES ($1, $2, TRUE, TRUE)", USER, int(quest))
        before = await snapshot()
        result = await simulate.run(None, server(), "quest", USER, quest)
        assert not result["allowed"] and "Déjà récompensée" in texts(result)
        assert await snapshot() == before

    run(scenario)


def test_commande_sans_creer_son_statut(monkeypatch):
    @discord.app_commands.command(name="essai", description="Essai")
    @command_enabled()
    async def essai(interaction: discord.Interaction):
        pass

    bot = SimpleNamespace(tree=SimpleNamespace(get_commands=lambda guild=None: [] if guild else [essai]))
    monkeypatch.setattr(command_permissions.settings, "get_role", lambda guild, key: None)

    async def scenario():
        await seed(0)
        before = await snapshot()
        CACHE.clear()
        result = await simulate.run(bot, server(), "command", USER, "essai")
        assert result["allowed"], texts(result)
        assert await snapshot() == before

    run(scenario)


def test_quete_remplacee_et_cible_forgee():
    async def scenario():
        _, quest = await seed(0)
        await db_manager.execute("UPDATE weekly_quests SET is_active = FALSE")
        result = await simulate.run(None, server(), "quest", USER, quest)
        assert not result["allowed"] and "plus en cours" in texts(result)
        for kind in ("quest", "purchase"):
            assert not (await simulate.run(None, server(), kind, USER, "²"))["allowed"]

    run(scenario)


def test_hermes_sans_gerer_les_roles():
    async def scenario():
        item, _ = await seed(250)
        before = await snapshot()
        result = await simulate.run(None, server(manage=False), "purchase", USER, item)
        assert not result["allowed"] and "Gérer les rôles" in texts(result)
        assert await snapshot() == before

    run(scenario)


@pytest.mark.parametrize("balance,manage,expected", [(500, True, "Achat accepté"), (0, True, "pas assez"),
                                                     (500, False, "serait remboursée")])
def test_location_de_salon_sans_rien_ecrire(monkeypatch, balance, manage, expected):
    category = SimpleNamespace(permissions_for=lambda who: who.guild_permissions)

    async def found(guild):
        return category

    monkeypatch.setattr(simulate.voice_rooms, "_category", found)

    async def scenario():
        await seed(balance)
        item = await db_manager.fetchval("INSERT INTO shop_items (kind, name, price, duration_days, enabled) "
                                         "VALUES ('voice_room', 'Salon', 100, 7, TRUE) RETURNING id")
        before = await snapshot()
        result = await simulate.run(None, server(manage=manage), "purchase", USER, str(item))
        assert expected in texts(result), texts(result)
        assert await snapshot() == before

    run(scenario)


# ── ticket, événement, automod ──────────────────────────────────────────────

async def seed_ticket_type():
    panel = await db_manager.fetchval(
        "INSERT INTO ticket_panels (guild_id, category_id, title, description) VALUES (1, 5, 'P', 'D') RETURNING id")
    return str(await db_manager.fetchval(
        "INSERT INTO ticket_types (panel_id, guild_id, slug, prefix, position, enabled, label, emoji, description, "
        "welcome_message, fields) VALUES ($1, 1, 'essai', 'essai', 1, TRUE, 'Essai', '🛠️', 'D', '', '[]'::jsonb) "
        "RETURNING id", panel))


@pytest.mark.parametrize("open_ticket,category_problems,expected,allowed", [
    (False, [], "Hermes peut créer le salon", True),
    (True, [], "déjà un ticket", False),
    (False, ["Hermes ne peut pas écrire dans cette catégorie."], "ne peut pas écrire", False),
])
def test_ticket_sans_rien_ecrire(monkeypatch, open_ticket, category_problems, expected, allowed):
    async def category(guild, key):
        return {"status": "ok" if not category_problems else "problems", "problems": category_problems, "notes": []}

    monkeypatch.setattr(simulate.checks, "_channel_setting", category)

    async def scenario():
        await seed(0)
        type_id = await seed_ticket_type()
        if open_ticket:
            await db_manager.execute(
                "INSERT INTO tickets (guild_id, channel_id, user_id, ticket_number, status, type_id) "
                "VALUES (1, 9, $1, 1, 'open', $2::int)", USER, int(type_id))
        before = await snapshot()
        result = await simulate.run(None, server(), "ticket", USER, type_id)
        assert result["allowed"] is allowed and expected in texts(result), texts(result)
        assert await snapshot() == before

    run(scenario)


def test_evenement_dans_les_limites_puis_jour_deja_pris(monkeypatch):
    from datetime import datetime, timedelta
    from utils import community_events as ce

    async def settings_of(guild):
        return await ce.config(), object(), object()

    monkeypatch.setattr(simulate.flow, "_settings", settings_of)
    monkeypatch.setattr(simulate.ce.settings, "get_role", lambda guild, key: None)
    day = (datetime.now(ce.PARIS) + timedelta(days=3)).replace(hour=20, minute=0, second=0, microsecond=0)
    target = f"{day:%d/%m/%Y %H:%M}"

    async def scenario():
        await seed(0)
        await db_manager.execute("INSERT INTO community_event_config (id) VALUES (TRUE) ON CONFLICT DO NOTHING")
        before = await snapshot()
        free = await simulate.run(None, server(), "event", USER, target)
        assert free["allowed"], texts(free)
        assert await snapshot() == before
        await db_manager.execute(
            "INSERT INTO community_events (guild_id, title, starts_at, ends_at, organizer_id) "
            "VALUES (1, 'E', $1::timestamptz, $1::timestamptz + interval '1 hour', $2)", day.astimezone(), USER)
        before = await snapshot()
        taken = await simulate.run(None, server(), "event", USER, target)
        assert not taken["allowed"] and "ce jour-là" in texts(taken), texts(taken)
        assert await snapshot() == before
        assert "illisible" in texts(await simulate.run(None, server(), "event", USER, "demain"))

    run(scenario)


def test_automod_cas_ouvert_sans_rien_ecrire():
    async def scenario():
        await seed(0)
        clean = await simulate.run(None, server(), "automod", USER, "statut")
        assert clean["allowed"] and "0 sur 5" in texts(clean)
        await db_manager.execute("INSERT INTO automod_cases (guild_id, user_id, ticket_channel_id) VALUES (1, $1, 9)", USER)
        before = await snapshot()
        result = await simulate.run(None, server(), "automod", USER, "statut")
        assert not result["allowed"] and "cas est ouvert" in texts(result)
        assert await snapshot() == before

    run(scenario)


def test_date_forgee_hors_plage(monkeypatch):
    from utils import community_events as ce

    async def settings_of(guild):
        return await ce.config(), object(), object()

    monkeypatch.setattr(simulate.flow, "_settings", settings_of)
    monkeypatch.setattr(simulate.ce.settings, "get_role", lambda guild, key: None)

    async def scenario():
        await seed(0)
        await db_manager.execute("INSERT INTO community_event_config (id) VALUES (TRUE) ON CONFLICT DO NOTHING")
        for forged in ("01/01/0001 10:00", "31/12/9999 23:59", "99/99/2030 10:00", "x"):
            result = await simulate.run(None, server(), "event", USER, forged)  # ne lève jamais
            assert not result["allowed"] and ("illisible" in texts(result) or "futur" in texts(result)
                                              or "30 jours" in texts(result)), (forged, texts(result))

    run(scenario)


def ad_server():
    guild = server()
    channel = SimpleNamespace(id=900, name="pubs")
    guild.get_channel = lambda i: channel if i == 900 else None
    return guild


@pytest.mark.parametrize("balance, allowed, words", [(800, True, "Il resterait 300"), (10, False, "Solde insuffisant")])
def test_publicite_sans_rien_ecrire(monkeypatch, balance, allowed, words):
    monkeypatch.setattr(simulate.ads, "channel_problem", lambda guild, channel_id: None)

    async def scenario():
        await seed(balance)
        await db_manager.execute("INSERT INTO ad_config (channel_id) VALUES (900)")
        before = await snapshot()
        result = await simulate.run(None, ad_server(), "ad", USER, "Venez jouer avec nous ce soir")
        assert result["allowed"] is allowed and words in texts(result), texts(result)
        assert await snapshot() == before

    run(scenario)


def test_publicite_fermee_et_texte_refuse():
    async def scenario():
        await seed(800)
        closed = await simulate.run(None, ad_server(), "ad", USER, "Venez jouer avec nous ce soir")
        short = await simulate.run(None, ad_server(), "ad", USER, "court")
        assert not closed["allowed"] and "fermées" in texts(closed)
        assert not short["allowed"] and "10 à 500" in texts(short)

    run(scenario)


def test_suggestion_quota_et_salon(monkeypatch):
    class Channel:
        def permissions_for(self, target):
            return discord.Permissions.all()

    async def not_muted(member):
        return False

    monkeypatch.setattr(simulate.suggestions, "TextChannelType", Channel)
    monkeypatch.setattr("utils.voice_rooms.is_muted", not_muted)
    monkeypatch.setattr(simulate.suggestions.settings, "get_int", lambda key: 900)
    channel = Channel()

    async def scenario():
        await seed(0)
        guild = server()
        guild.get_channel = lambda i: channel
        free = await simulate.run(None, guild, "suggestion", USER, "Un salon pour les jeux de société")
        assert free["allowed"] and "0 suggestion(s) sur 3" in texts(free), texts(free)
        for _ in range(3):
            await db_manager.execute("INSERT INTO suggestions (guild_id, user_id, content) VALUES (1, $1, 'x')", USER)
        before = await snapshot()
        full = await simulate.run(None, guild, "suggestion", USER, "Un salon pour les jeux de société")
        assert not full["allowed"] and "ces dernières 24 h" in texts(full)
        assert await snapshot() == before

    run(scenario)
