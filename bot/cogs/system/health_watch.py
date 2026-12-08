"""Surveillance croisée : le bot guette web-api et signale ses propres erreurs avec leur trace.

Toutes les minutes : ``GET /health`` de web-api. Trois échecs de suite → alerte ; au premier succès
suivant → « rétabli ». Toutes les 15 secondes, les ``ERROR`` captés partent dans ``alert_channel``
(repli : journal d'administration), avec l'anti-bruit de ``utils.error_reports``.
"""
import logging
import os
import time
from datetime import datetime, timezone

from discord.ext import commands, tasks

from utils import settings
from utils.alerting import DownTracker
from utils.error_reports import ReportPolicy
from utils.health_alerts import (error_capture, log_paths, probe_web_api, report_errors, send_alert,
                                 watch_step, web_api_fields)

logger = logging.getLogger(__name__)


class HealthWatch(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.tracker = DownTracker(threshold=3, renotify_s=1800)
        self.policy = ReportPolicy()
        self.fails = 0  # contrôles de web-api échoués de suite (champ de l'embed)
        self.watch.start()
        self.report.start()

    def cog_unload(self):
        self.watch.cancel()
        self.report.cancel()

    @tasks.loop(minutes=1)
    async def watch(self):
        # Pas de relevé d'exception : une erreur hors réseau arrêterait la boucle définitivement.
        try:
            guild = self.bot.get_guild(int(os.getenv('GUILD_ID', '0')))
            if guild is None:
                return

            now = datetime.now(timezone.utc)
            result = await probe_web_api()
            self.fails = 0 if result.ok else self.fails + 1

            async def send(text: str, kind: str) -> None:
                await send_alert(guild, text, kind=kind, fields=web_api_fields(now, self.fails, result.detail),
                                 log_files=log_paths("web-api.log", "bot.log"), service="web-api", now=now)

            await watch_step(self.tracker, result.ok, time.monotonic(), now, send)
        except Exception:
            logger.warning("Surveillance de santé en échec", exc_info=True)

    @tasks.loop(seconds=15)
    async def report(self):
        try:
            guild = self.bot.get_guild(int(os.getenv('GUILD_ID', '0')))
            if guild is None:  # les erreurs attendent dans la file
                return
            error_capture.requeue(await report_errors(
                guild, error_capture.drain(), self.policy, time.monotonic(), datetime.now(timezone.utc)))
        except Exception:
            logger.warning("Envoi des erreurs en échec", exc_info=True)

    @watch.before_loop
    @report.before_loop
    async def _before_watch(self):
        await self.bot.wait_until_ready()
        await settings.ready.wait()


async def setup(bot: commands.Bot):
    await bot.add_cog(HealthWatch(bot))
