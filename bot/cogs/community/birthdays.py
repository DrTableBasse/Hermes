"""Anniversaires : commandes ``/anniversaire`` et passages (09:00 Paris, puis toutes les 10 min)."""
import asyncio
import logging
import os
from datetime import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.community import birthdays
from utils.core import settings
from utils.access.command_manager import command_enabled
from utils.core.database import db_manager
from utils.community.tenure import PARIS

logger = logging.getLogger(__name__)


class Birthdays(commands.Cog):
    anniversaire = app_commands.Group(name="anniversaire", description="Ton anniversaire", guild_only=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._lock = asyncio.Lock()  # un seul passage à la fois : ni double annonce ni double rôle

    async def cog_load(self):
        self.daily_pass.start()
        self.catch_up.start()

    async def cog_unload(self):
        self.daily_pass.cancel()
        self.catch_up.cancel()

    async def run_pass(self) -> None:
        """Retraits échus puis anniversaires du jour. Ne lève jamais."""
        try:
            guild = self.bot.get_guild(int(os.getenv("GUILD_ID", "0") or "0"))
            if guild is None or guild.unavailable or not guild.chunked:
                logger.warning("Anniversaires : serveur ou liste des membres indisponible, passage reporté")
                return
            async with self._lock:
                try:
                    await birthdays.remove_expired_roles(guild)
                except Exception as e:
                    logger.error("Retrait des rôles d'anniversaire : %s", e, exc_info=True)
                await birthdays.run_day(guild, discord.utils.utcnow())
        except Exception as e:
            logger.error("Passage des anniversaires : %s", e, exc_info=True)

    @tasks.loop(time=time(9, 0, tzinfo=PARIS))
    async def daily_pass(self):
        await self.run_pass()

    @tasks.loop(minutes=10)
    async def catch_up(self):
        """Premier tour au démarrage : rattrapage du jour et retraits."""
        await self.run_pass()

    @daily_pass.before_loop
    @catch_up.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()
        await settings.ready.wait()

    @anniversaire.command(name="definir", description="Enregistrer ton anniversaire (jour et mois, sans l'année)")
    @app_commands.describe(jour="Jour du mois", mois="Mois, de 1 à 12")
    @command_enabled()
    async def definir(self, interaction: discord.Interaction, jour: app_commands.Range[int, 1, 31],
                      mois: app_commands.Range[int, 1, 12]):
        await interaction.response.defer(ephemeral=True)
        row = await db_manager.fetchrow("SELECT * FROM birthday_set($1, $2, $3)", interaction.user.id, jour, mois)
        message = birthdays.parse_status_message(row["status"], row["next_change"])
        if row["status"] == "ok":
            message += " En l'enregistrant, tu acceptes qu'il soit annoncé sur Discord."
        await interaction.followup.send(message, ephemeral=True)

    @anniversaire.command(name="retirer", description="Effacer ton anniversaire")
    @command_enabled()
    async def retirer(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await db_manager.execute("DELETE FROM birthdays WHERE user_id = $1", interaction.user.id)
        await interaction.followup.send("✅ Ton anniversaire n'est plus enregistré.", ephemeral=True)

    @anniversaire.command(name="voir", description="Voir ton anniversaire enregistré")
    @command_enabled()
    async def voir(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        row = await db_manager.fetchrow("SELECT day, month FROM birthdays WHERE user_id = $1", interaction.user.id)
        message = (f"🎂 Ton anniversaire : **{row['day']:02d}/{row['month']:02d}**." if row
                   else "Aucun anniversaire enregistré. Utilise /anniversaire definir.")
        await interaction.followup.send(message, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Birthdays(bot))
