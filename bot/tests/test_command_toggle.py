"""Désactivation des commandes : la clé est le nom complet (``tombola creer``)."""
import asyncio
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from discord import app_commands  # noqa: E402

from utils.access import command_manager as cm  # noqa: E402


class Cog:
    @cm.command_enabled()
    async def run(self, interaction):
        interaction.ran = True


def command(name, gated=True):
    async def callback(interaction):
        pass

    if gated:
        setattr(callback, cm.TOGGLE_ATTR, True)
    return app_commands.Command(name=name, description=name, callback=callback)


def test_noms_complets_et_commandes_sans_controle_exclues():
    groups = []
    for root in ("tombola", "pari"):
        group = app_commands.Group(name=root, description=root)
        group.add_command(command("creer"))
        groups.append(group)
    tree = [*groups, command("blague"), command("audit", gated=False)]
    assert set(cm.toggleable_names(tree)) == {"tombola creer", "pari creer", "blague"}


def test_le_decorateur_marque_la_commande():
    assert getattr(Cog.run, cm.TOGGLE_ATTR) is True


@pytest.mark.parametrize("name, ran", [("tombola creer", False), ("pari creer", True)])
def test_sous_commandes_homonymes_independantes(monkeypatch, name, ran):
    asked, sent = [], []

    async def get(key, guild_id=None, use_cache=True):
        asked.append((key, guild_id))
        return key != "tombola creer"

    async def by(key, guild_id=None):
        return "Admin"

    async def send_message(**kw):
        sent.append(kw["embed"].description)

    monkeypatch.setattr(cm.CommandStatusManager, "get", staticmethod(get))
    monkeypatch.setattr(cm.CommandStatusManager, "get_disabled_by", staticmethod(by))
    it = NS(command=NS(name="creer", qualified_name=name), guild_id=7, ran=False,
            response=NS(send_message=send_message))
    asyncio.run(Cog().run(it))
    assert asked == [(name, 7)] and it.ran is ran
    assert sent == ([] if ran else [f"🔒 La commande `/{name}` a été désactivée par **Admin**."])
