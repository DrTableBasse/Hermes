"""Surveillance croisée : le bot guette web-api et signale ses propres erreurs en rafale.

Toutes les minutes : ``GET /health`` de web-api. Trois échecs de suite → alerte ; au premier succès
suivant → « rétabli ». Un compteur de logs ERROR alerte aux dépassements du seuil. Les messages vont
dans ``alert_channel`` (repli : journal d'administration), sans mention.
"""
import logging
import os
import time
from datetime import datetime, timezone

from discord.ext import commands, tasks

from utils import settings
from utils.alerting import DownTracker
from utils.health_alerts import ErrorCounterHandler, check_web_api, format_alert, send_alert, watch_step

logger = logging.getLogger(__name__)


class HealthWatch(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.tracker = DownTracker(threshold=3, renotify_s=1800)
        self.errors = ErrorCounterHandler(limit=20, window_s=300)
        logging.getLogger().addHandler(self.errors)
        self.watch.start()

    def cog_unload(self):
        logging.getLogger().removeHandler(self.errors)
        self.watch.cancel()

    @tasks.loop(minutes=1)
    async def watch(self):
        # Pas de relevé d'exception : une erreur hors réseau arrêterait la boucle définitivement.
        try:
            guild = self.bot.get_guild(int(os.getenv('GUILD_ID', '0')))
            if guild is None:
                return

            async def send(text: str) -> None:
                await send_alert(guild, text)

            now = datetime.now(timezone.utc)
            await watch_step(self.tracker, await check_web_api(), time.monotonic(), now, send)
            if self.errors.pending:
                self.errors.pending = False
                await send(format_alert("errors", now))
        except Exception:
            logger.warning("Surveillance de santé en échec", exc_info=True)

    @watch.before_loop
    async def _before_watch(self):
        await self.bot.wait_until_ready()
        await settings.ready.wait()


async def setup(bot: commands.Bot):
    await bot.add_cog(HealthWatch(bot))
