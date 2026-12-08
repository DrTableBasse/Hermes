"""Boutons persistants d'un salon loué (dans son chat et dans les rappels en MP)."""
from __future__ import annotations

import os

import discord

from utils.crash_notice import guard

NOTICE = ("🔊 Ce salon est à toi. Les boutons ci-dessous sont réservés au locataire.\n"
          "-# Les messages écrits ici sont conservés et lisibles par le staff.")
ACTIONS = {"rename": "Renommer", "limit": "Places", "lock": "Verrouiller / Ouvrir", "invite": "Inviter",
           "expel": "Expulser", "block": "Bloquer", "unblock": "Débloquer", "renew": "Renouveler (1 sem.)"}
PICKS = {"invite": "Qui inviter ?", "expel": "Qui expulser ?", "block": "Qui bloquer ?",
         "unblock": "Qui débloquer ?"}
RENEWALS = {
    "funds": "Tu n'as pas assez de WafiPièces.", "banned": "La location t'est interdite.",
    "too_far": "Tu ne peux pas payer plus de 4 semaines d'avance.", "not_found": "Cette location est terminée.",
    "unavailable": "La location n'est plus proposée.", "not_member": "Membre introuvable sur le serveur.",
}


def renewal_message(result: dict) -> str:
    if result["status"] == "renewed":
        return "✅ Salon renouvelé pour une semaine."
    return RENEWALS.get(result["status"], "Renouvellement impossible.")


class ControlButton(discord.ui.DynamicItem[discord.ui.Button], template=r"salon:(?P<rental>\d+):(?P<action>[a-z]+)"):
    def __init__(self, rental_id: int, action: str):
        super().__init__(discord.ui.Button(label=ACTIONS.get(action, action), style=discord.ButtonStyle.secondary,
                                           custom_id=f"salon:{rental_id}:{action}"))
        self.rental_id, self.action = rental_id, action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["rental"]), match["action"])

    @guard
    async def callback(self, interaction: discord.Interaction):
        from utils import voice_room_handlers
        await voice_room_handlers.on_control(interaction, self.rental_id, self.action)


class DmButton(discord.ui.DynamicItem[discord.ui.Button],
               template=r"salondm:(?P<rental>\d+):(?P<action>renew|abandon)"):
    def __init__(self, rental_id: int, action: str):
        renew = action == "renew"
        super().__init__(discord.ui.Button(
            label="Renouveler" if renew else "Abandonner le salon",
            style=discord.ButtonStyle.success if renew else discord.ButtonStyle.danger,
            custom_id=f"salondm:{rental_id}:{action}"))
        self.rental_id, self.action = rental_id, action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["rental"]), match["action"])

    @guard
    async def callback(self, interaction: discord.Interaction):
        from utils import voice_room_handlers
        guild = interaction.client.get_guild(int(os.getenv("GUILD_ID", "0")))
        await voice_room_handlers.on_dm(interaction, guild, self.rental_id, self.action)


def dm_view(rental_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(DmButton(rental_id, "renew"))
    view.add_item(DmButton(rental_id, "abandon"))
    return view


async def send_controls(channel, rental_id: int):
    view = discord.ui.View(timeout=None)
    for action in ACTIONS:
        view.add_item(ControlButton(rental_id, action))
    return await channel.send(NOTICE, view=view)
