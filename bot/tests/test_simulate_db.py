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
          "weekly_quests", "user_voice_data", "command_status", "voice_rentals")


class Role:
    def __init__(self, role_id, name="Rôle d'essai"):
        self.id, self.name, self.managed, self.permissions = role_id, name, False, discord.Permissions.none()

    def is_assignable(self):
        return True


async def snapshot():
    return {t: await db_manager.fetch(f"SELECT * FROM {t} ORDER BY 1") for t in TABLES}


def server(roles=(), manage=True):
    sold = Role(500)
    member = SimpleNamespace(id=USER, roles=list(roles), guild_permissions=discord.Permissions.none())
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
