"""Panneau de tickets : message permanent avec liste déroulante, formulaire propre à chaque type.

La commande de publication est ``/ticket panneau`` (groupe staff de ``ticket_manager``). Les types
viennent de la base (``ticket_types``) : ils se modifient depuis le site sans redéploiement.
"""
import logging
from typing import Optional, Sequence

import discord
from discord.ext import commands

from utils.database import db_manager
from utils.embed_style import Colors, hermes_embed
from utils.ticket_types import (
    LONG_MAX, SHORT_MAX, TicketType, create_ticket_from_type, get_type, load_types,
)

logger = logging.getLogger(__name__)

SELECT_ID = "ticket_panel_select"
MAX_OPTIONS = 25
TITLE_MAX = 45


def build_options(types: Sequence[TicketType]) -> list[discord.SelectOption]:
    return [
        discord.SelectOption(
            label=t.label[:100], value=str(t.id), emoji=t.emoji or None,
            description=(t.description[:100] or None),
        )
        for t in list(types)[:MAX_OPTIONS]
    ]


def _message_for(result) -> str:
    if result.status == "opened":
        return f"✅ Ton ticket a été créé : {result.channel.mention}"
    if result.status == "already":
        return "❌ Tu as déjà un ticket ouvert. Ferme-le avant d'en ouvrir un autre."
    if result.status == "invalid":
        return "❌ " + "\n".join(result.errors)
    if result.status == "unavailable":
        return "❌ Ce type de ticket n'est plus disponible. Choisis-en un autre dans la liste."
    return "❌ Création impossible (catégorie introuvable ou droits manquants). Contacte un administrateur."


class TicketTypeModal(discord.ui.Modal):
    """Formulaire d'un type : un champ par ``TicketField`` (5 au plus, limite de Discord)."""

    def __init__(self, ticket_type: TicketType):
        super().__init__(title=ticket_type.label[:TITLE_MAX], timeout=900)
        self.ticket_type = ticket_type
        for spec in ticket_type.fields[:5]:
            self.add_item(discord.ui.TextInput(
                label=spec.label[:TITLE_MAX],
                style=discord.TextStyle.paragraph if spec.long else discord.TextStyle.short,
                required=spec.required,
                placeholder=(spec.placeholder or "")[:100] or None,
                max_length=LONG_MAX if spec.long else SHORT_MAX,
            ))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        answers = [child.value for child in self.children]
        result = await create_ticket_from_type(
            interaction.client, interaction.guild, interaction.user, self.ticket_type.id, answers)
        await interaction.followup.send(_message_for(result), ephemeral=True)


class TicketTypeSelect(discord.ui.Select):
    def __init__(self, types: Sequence[TicketType]):
        options = build_options(types) or [discord.SelectOption(label="Aucun type disponible", value="0")]
        super().__init__(custom_id=SELECT_ID, placeholder="Choisis un type de ticket…",
                         min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        try:
            type_id = int(interaction.data["values"][0])
        except (KeyError, IndexError, ValueError):
            type_id = 0
        ticket_type = await get_type(type_id) if type_id else None
        if ticket_type is None or not ticket_type.enabled:
            await interaction.response.send_message(
                "❌ Ce type de ticket n'est plus disponible. Choisis-en un autre dans la liste.", ephemeral=True)
            return
        await interaction.response.send_modal(TicketTypeModal(ticket_type))
        # Sans cette remise à zéro, le type choisi reste coché et ne peut plus être rechoisi.
        try:
            types = await load_types(interaction.guild.id)
            await interaction.message.edit(view=TicketPanelView(types))
        except (discord.HTTPException, AttributeError):
            logger.debug("Panneau de tickets : sélection non remise à zéro")


class TicketPanelView(discord.ui.View):
    def __init__(self, types: Sequence[TicketType] = ()):
        super().__init__(timeout=None)
        self.add_item(TicketTypeSelect(types))


def panel_embed(panel) -> discord.Embed:
    embed = hermes_embed(title=panel["title"], description=panel["description"],
                         color=panel["color"] or Colors.BLUE)
    if panel["footer"]:
        embed.set_footer(text=panel["footer"])
    return embed


async def publish_panel(bot, guild: discord.Guild,
                        channel: Optional[discord.TextChannel] = None) -> Optional[discord.Message]:
    """Publie le panneau, ou met à jour le message existant (types modifiés depuis le site)."""
    panel = await db_manager.fetchrow(
        "SELECT id, channel_id, message_id, title, description, color, footer "
        "FROM ticket_panels WHERE guild_id = $1 ORDER BY id LIMIT 1", guild.id)
    if panel is None:
        return None
    if channel is None and panel["channel_id"]:
        channel = guild.get_channel(panel["channel_id"])
    if channel is None:
        return None

    types = await load_types(guild.id)
    embed = panel_embed(panel)
    view = TicketPanelView(types) if types else None

    message = None
    if panel["message_id"] and panel["channel_id"] == channel.id:
        try:
            message = await channel.fetch_message(panel["message_id"])
            await message.edit(embed=embed, view=view)
        except discord.NotFound:
            message = None
    if message is None:
        message = await channel.send(embed=embed, view=view)
    await db_manager.execute(
        "UPDATE ticket_panels SET channel_id = $2, message_id = $3 WHERE id = $1",
        panel["id"], channel.id, message.id)
    return message


class TicketPanelCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        # Vue persistante : la liste déroulante répond encore après un redémarrage.
        self.bot.add_view(TicketPanelView())


async def setup(bot):
    await bot.add_cog(TicketPanelCog(bot))
