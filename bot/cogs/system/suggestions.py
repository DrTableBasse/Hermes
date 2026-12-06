"""Suggestions (``/suggerer``, ``/suggestion statut``)."""
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils import suggestions
from utils.command_manager import command_enabled
from utils.decorators import administration_only
from utils.suggestions_views import VoteButton

logger = logging.getLogger(__name__)

STATUS_CHOICES = [app_commands.Choice(name=label.split(" ", 1)[1], value=key)
                  for key, (label, _) in suggestions.STATUSES.items() if key != "open"]


class Community(commands.Cog):
    suggestion = app_commands.Group(name="suggestion", description="Suggestions du serveur", guild_only=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(VoteButton)

    # ── Suggestions ──
    @app_commands.command(name="suggerer", description="Proposer une fonctionnalité pour le serveur Discord ou le site")
    @app_commands.describe(texte="Ta fonctionnalité (10 à 1000 caractères, sans lien)")
    @app_commands.guild_only()
    @command_enabled()
    async def suggerer(self, interaction: discord.Interaction, texte: app_commands.Range[str, 10, 1000]):
        await interaction.response.defer(ephemeral=True)
        result = await suggestions.propose(interaction.guild, interaction.user, texte)
        await interaction.followup.send(
            f"✅ Suggestion n° {result['id']} publiée." if result["status"] == "ok" else result["error"], ephemeral=True)

    @suggestion.command(name="statut", description="Changer le statut d'une suggestion (staff)")
    @app_commands.describe(numero="Numéro de la suggestion", statut="Nouveau statut", note="Réponse affichée sous la suggestion")
    @app_commands.choices(statut=STATUS_CHOICES)
    @command_enabled()
    @administration_only()
    async def suggestion_statut(self, interaction: discord.Interaction, numero: int,
                                statut: app_commands.Choice[str], note: app_commands.Range[str, 0, 1000] = ""):
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(
            await suggestions.set_status(interaction.guild, interaction.user, numero, statut.value, note), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Community(bot))
