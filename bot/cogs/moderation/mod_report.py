"""Rapport hebdomadaire de modération, posté le lundi à 09:00 (Europe/Paris)."""
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils import automod_store, moderation_report, settings
from utils.command_manager import command_enabled
from utils.decorators import administration_only

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
SEND_HOUR = 9
NO_PING = discord.AllowedMentions.none()


class ModerationReportCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._loop.start()

    def cog_unload(self):
        self._loop.cancel()

    async def _find_channel(self, guild):
        """Salon du rapport ; à défaut, salon du journal de l'automod."""
        channel = await settings.configured_channel(guild, "mod_report_channel")
        if channel is not None:
            return channel
        cfg = await automod_store.load_config(guild.id)
        return guild.get_channel(cfg.log_channel_id) if cfg.log_channel_id else None

    async def run_due(self, now: datetime) -> None:
        local = now.astimezone(PARIS)
        # Dû dès le lundi 09:00 ; tout retard (redémarrage, panne) est rattrapé le reste de la semaine.
        if local.weekday() == 0 and local.hour < SEND_HOUR:
            return
        start, end = moderation_report.week_bounds(local)
        for guild in self.bot.guilds:
            await self._send(guild, start, end)

    async def _send(self, guild, start, end, force: bool = False):
        if not force and not await moderation_report.claim_week(start):
            return
        try:
            channel = await self._find_channel(guild)
            if channel is None:
                logger.warning("Rapport de modération : aucun salon (réglage mod_report_channel)")
                await moderation_report.release_week(start)
                return
            stats = await moderation_report.collect_stats(guild.id, start, end)
            await channel.send(embed=moderation_report.build_embed(stats), allowed_mentions=NO_PING)
        except Exception:
            logger.exception("Rapport de modération non envoyé")
            if not force:
                await moderation_report.release_week(start)

    @tasks.loop(minutes=15)
    async def _loop(self):
        await self.run_due(datetime.now(timezone.utc))

    @_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    moderation = app_commands.Group(name="moderation", description="Outils de modération (staff)")

    @moderation.command(name="rapport", description="Générer le rapport des 7 derniers jours")
    @command_enabled()
    @administration_only()
    async def rapport(self, interaction: discord.Interaction):
        from datetime import timedelta
        end = datetime.now(PARIS).date() + timedelta(days=1)
        start = end - timedelta(days=7)
        stats = await moderation_report.collect_stats(interaction.guild.id, start, end)
        await interaction.response.send_message(
            embed=moderation_report.build_embed(stats), ephemeral=True, allowed_mentions=NO_PING)


async def setup(bot):
    await bot.add_cog(ModerationReportCog(bot))
