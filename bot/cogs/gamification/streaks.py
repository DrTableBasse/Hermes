"""Système de streaks vocaux quotidiens."""
import logging
from datetime import time
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands, tasks
from utils.core.database import streak_manager
from utils.access.command_manager import command_enabled
from utils.core.embed_style import hermes_embed, Colors

logger = logging.getLogger(__name__)


class StreaksCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.expire_streaks.start()

    async def cog_unload(self):
        self.expire_streaks.cancel()

    @tasks.loop(time=time(0, 2, tzinfo=ZoneInfo("Europe/Paris")))
    async def expire_streaks(self):
        await self._expire()

    @expire_streaks.before_loop
    async def before_expire(self):
        await self.bot.wait_until_ready()
        await self._expire()  # rattrapage si le bot était arrêté à minuit

    async def _expire(self):
        try:
            await streak_manager.expire_broken()
        except Exception as e:
            logger.warning("Séries rompues non remises à zéro : %s", e)

    @app_commands.command(name="streak", description="Afficher vos séries (vocal et messages)")
    @command_enabled(guild_specific=True)
    async def streak_cmd(self, interaction: discord.Interaction, user: discord.Member = None):
        target = user or interaction.user
        data = await streak_manager.get_streak(target.id)
        messages = await streak_manager.get_message_streak(target.id)

        if data and data['current_streak'] >= 14:
            color = Colors.RED
            streak_icon = "🔥🔥🔥"
        elif data and data['current_streak'] >= 7:
            color = Colors.ORANGE
            streak_icon = "🔥🔥"
        elif data and data['current_streak'] >= 1:
            color = Colors.YELLOW
            streak_icon = "🔥"
        else:
            color = Colors.GREY
            streak_icon = "❄️"

        embed = hermes_embed(
            title=f"{streak_icon}  Séries  ─  {target.display_name}",
            color=color,
            thumbnail_url=target.display_avatar.url,
        )
        if data:
            multiplier = float(data['xp_multiplier'])
            embed.add_field(name="Série en vocal", value=f"**{data['current_streak']}** j", inline=True)
            embed.add_field(name="Record vocal", value=f"🏆 **{data['max_streak']}** j", inline=True)
            embed.add_field(name="Multiplicateur", value=f"✨ **x{multiplier:.1f}**", inline=True)
            if data['current_streak'] >= 14:
                embed.set_footer(text="Multiplicateur x2.0 actif !  ·  Hermes · SaucisseLand")
            elif data['current_streak'] >= 7:
                embed.set_footer(text="Multiplicateur x1.5 actif !  ·  Hermes · SaucisseLand")
        else:
            embed.description = "Aucune série en vocal. Rejoins un vocal pour commencer !"

        if messages:
            embed.add_field(name="Série en messages", value=f"**{messages['current_streak']}** j", inline=True)
            embed.add_field(name="Record messages", value=f"🏆 **{messages['max_streak']}** j", inline=True)

        await interaction.response.send_message(embed=embed)


async def setup(bot):
    await bot.add_cog(StreaksCog(bot))
