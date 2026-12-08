"""Alertes live : passages Twitch (2 min) et YouTube (10 min). Les réglages se font sur le site (administrateurs)."""
import logging
import os

from discord.ext import commands, tasks

from utils import live_alerts as live
from utils import live_keys

logger = logging.getLogger(__name__)


class LiveAlerts(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        try:
            await live_keys.migrate()
        except Exception as e:
            logger.error("Rechiffrement des clés : %s", e, exc_info=True)
        self.twitch_loop.start()
        self.youtube_loop.start()

    async def cog_unload(self):
        self.twitch_loop.cancel()
        self.youtube_loop.cancel()

    def _guild(self):
        guild = self.bot.get_guild(int(os.getenv("GUILD_ID", "0") or "0"))
        return None if guild is None or guild.unavailable else guild

    @tasks.loop(minutes=2)
    async def twitch_loop(self):
        guild = self._guild()
        if guild is not None:
            try:
                await live.check_twitch(guild)
            except Exception as e:
                logger.error("Passage Twitch : %s", e, exc_info=True)

    @tasks.loop(minutes=10)
    async def youtube_loop(self):
        guild = self._guild()
        if guild is not None:
            try:
                await live.check_youtube(guild)
                await live.purge_old()
            except Exception as e:
                logger.error("Passage YouTube : %s", e, exc_info=True)

    @twitch_loop.before_loop
    @youtube_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(LiveAlerts(bot))
