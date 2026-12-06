"""/contester : un membre conteste une sanction, le staff tranche dans le ticket."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.moderation import appeal_actions
from utils.access.command_manager import command_enabled

logger = logging.getLogger(__name__)


class AppealsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(appeal_actions.AppealView(self.bot))

    @app_commands.command(name="contester", description="Contester une sanction : le staff examine ton dossier")
    @app_commands.describe(motif="Explique pourquoi tu contestes")
    @app_commands.checks.cooldown(1, 60.0, key=lambda i: i.user.id)
    @command_enabled()
    async def contester(self, interaction: discord.Interaction,
                        motif: app_commands.Range[str, 5, 1000]):
        await interaction.response.defer(ephemeral=True)
        try:
            result = await appeal_actions.open_appeal_for(self.bot, interaction.guild, interaction.user, motif)
        except Exception:
            logger.exception("Contestation non ouverte pour %s", interaction.user.id)
            await interaction.followup.send(
                "Impossible d'ouvrir la contestation pour le moment. Réessaie plus tard.", ephemeral=True)
            return
        if result.status == "nothing":
            text = "Tu n'as aucune sanction récente à contester."
        elif result.status == "opened":
            text = f"Ta contestation est ouverte : {result.channel.mention}. Le staff te répondra là-bas."
        elif result.status == "already":
            text = "Tu as déjà une contestation en cours. Le staff la traite."
        else:
            text = "Impossible d'ouvrir la contestation pour le moment. Réessaie plus tard."
        await interaction.followup.send(text, ephemeral=True)


async def setup(bot):
    await bot.add_cog(AppealsCog(bot))
