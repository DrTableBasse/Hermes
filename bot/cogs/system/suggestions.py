"""Suggestions (``/suggerer``, ``/suggestion statut``), sondages (``/sondage``) et starboard."""
import asyncio
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils import polls, starboard, suggestions
from utils.command_manager import command_enabled
from utils.decorators import administration_only
from utils.polls_views import OptionButton
from utils.suggestions_views import VoteButton

logger = logging.getLogger(__name__)

STATUS_CHOICES = [app_commands.Choice(name=label.split(" ", 1)[1], value=key)
                  for key, (label, _) in suggestions.STATUSES.items() if key != "open"]
DURATION_CHOICES = [app_commands.Choice(name=name, value=minutes) for name, minutes in polls.DURATIONS.items()]


class Community(commands.Cog):
    suggestion = app_commands.Group(name="suggestion", description="Suggestions du serveur", guild_only=True)
    sondage = app_commands.Group(name="sondage", description="Sondages du serveur", guild_only=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._star_locks: dict[int, asyncio.Lock] = {}

    async def cog_load(self):
        self.bot.add_dynamic_items(VoteButton, OptionButton)
        self.close_polls.start()

    async def cog_unload(self):
        self.close_polls.cancel()

    def _guild(self):
        guild = self.bot.get_guild(int(os.getenv("GUILD_ID", "0") or "0"))
        return None if guild is None or guild.unavailable else guild

    @tasks.loop(minutes=1)
    async def close_polls(self):
        guild = self._guild()
        if guild is not None:
            await polls.close_due(guild)

    @close_polls.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    # ── Suggestions ──
    @app_commands.command(name="suggerer", description="Proposer une idée pour le serveur")
    @app_commands.describe(texte="Ton idée (10 à 1000 caractères, sans lien)")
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

    # ── Sondages ──
    @sondage.command(name="creer", description="Lancer un sondage dans ce salon")
    @app_commands.describe(question="La question", options="2 à 5 options séparées par |", duree="Durée du sondage",
                           choix_multiple="Autoriser plusieurs choix")
    @app_commands.choices(duree=DURATION_CHOICES)
    @command_enabled()
    async def sondage_creer(self, interaction: discord.Interaction, question: app_commands.Range[str, 5, 200],
                            options: app_commands.Range[str, 3, 450], duree: app_commands.Choice[int],
                            choix_multiple: bool = False):
        await interaction.response.defer(ephemeral=True)
        if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
            await interaction.followup.send("Lance le sondage dans un salon textuel.", ephemeral=True)
            return
        result = await polls.create(interaction.guild, interaction.channel, interaction.user, question, options,
                                    duree.value, choix_multiple)
        await interaction.followup.send(
            f"✅ Sondage n° {result['id']} lancé." if result["status"] == "ok" else result["error"], ephemeral=True)

    @sondage.command(name="cloturer", description="Clore un sondage maintenant (créateur ou staff)")
    @app_commands.describe(numero="Numéro du sondage")
    @command_enabled()
    async def sondage_cloturer(self, interaction: discord.Interaction, numero: int):
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(await polls.cancel_by(interaction.guild, interaction.user, numero), ephemeral=True)

    # ── Starboard ──
    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        await self._stars(payload)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        await self._stars(payload)

    async def _stars(self, payload):
        if str(payload.emoji) != starboard.STAR or payload.guild_id != int(os.getenv("GUILD_ID", "0") or "0"):
            return
        guild = self._guild()
        if guild is None:
            return
        lock = self._star_locks.setdefault(payload.message_id, asyncio.Lock())
        async with lock:  # un seul passage par message : jamais deux reprises
            try:
                await starboard.on_reaction_change(guild, payload.channel_id, payload.message_id)
            except Exception as e:
                logger.error("Starboard : %s", e, exc_info=True)
        if not lock.locked():
            self._star_locks.pop(payload.message_id, None)


async def setup(bot):
    await bot.add_cog(Community(bot))
