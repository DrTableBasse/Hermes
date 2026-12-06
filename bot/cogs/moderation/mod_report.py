"""Rapport hebdomadaire de modération, posté le lundi à 09:00 (Europe/Paris)."""
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.moderation import automod_actions, automod_store, moderation_report
from utils.core import settings
from utils.access.command_manager import command_enabled

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
SEND_HOUR = 9
NO_PING = discord.AllowedMentions.none()
RETRY_DELAY = timedelta(hours=1)


class ModerationReportCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._warned: set[tuple[int, object]] = set()    # (serveur, semaine) déjà signalés sans salon
        self._blocked_until: dict[int, datetime] = {}    # serveur -> pas de nouvel essai avant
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
            if now < self._blocked_until.get(guild.id, now):
                continue
            await self._send(guild, start, end, now=now)

    async def _send(self, guild, start, end, force: bool = False, now: datetime | None = None):
        if not force and not await moderation_report.claim_week(guild.id, start):
            return
        now = now or datetime.now(timezone.utc)
        try:
            channel = await self._find_channel(guild)
            if channel is None:
                if (guild.id, start) not in self._warned:
                    self._warned.add((guild.id, start))
                    logger.warning("Rapport de modération : aucun salon (réglage mod_report_channel)")
                self._blocked_until[guild.id] = now + RETRY_DELAY
                await moderation_report.release_week(guild.id, start)
                return
            stats = await moderation_report.collect_stats(guild.id, start, end)
            await channel.send(embed=moderation_report.build_embed(stats), allowed_mentions=NO_PING)
            self._blocked_until.pop(guild.id, None)
        except Exception:
            # Trace complète à la première panne seulement ; ensuite un essai par heure.
            first = guild.id not in self._blocked_until
            (logger.exception if first else logger.warning)("Rapport de modération non envoyé")
            self._blocked_until[guild.id] = now + RETRY_DELAY
            if not force:
                await moderation_report.release_week(guild.id, start)

    @tasks.loop(minutes=15)
    async def _loop(self):
        await self.run_due(datetime.now(timezone.utc))

    @_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    moderation = app_commands.Group(name="moderation", description="Outils de modération (staff)")

    @moderation.command(name="rapport", description="Générer le rapport des 7 derniers jours")
    @command_enabled()
    async def rapport(self, interaction: discord.Interaction):
        if not automod_actions.is_staff(interaction.user):  # même critère que les boutons du staff
            await interaction.response.send_message("Réservé au staff.", ephemeral=True)
            return
        end = datetime.now(PARIS).date() + timedelta(days=1)
        start = end - timedelta(days=7)
        stats = await moderation_report.collect_stats(interaction.guild.id, start, end)
        await interaction.response.send_message(
            embed=moderation_report.build_embed(stats), ephemeral=True, allowed_mentions=NO_PING)


async def setup(bot):
    await bot.add_cog(ModerationReportCog(bot))
