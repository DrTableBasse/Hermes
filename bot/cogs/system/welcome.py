import logging

import discord
from discord.ext import commands

from utils import settings

logger = logging.getLogger(__name__)


def welcome_embed(member: discord.Member, used_invite: discord.Invite | None = None) -> discord.Embed:
    embed = discord.Embed(
        title="🎉 Bienvenue sur le serveur !",
        description=(
            f"Salut {member.mention}, bienvenue chez nous ! 🎊\n"
            "Nous sommes heureux de t'accueillir. "
            "Consulte le règlement et amuse-toi bien !"
        ),
        color=0x2ECC71,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    if used_invite and used_invite.inviter:
        embed.add_field(
            name="Invitation",
            value=f"Invité par {used_invite.inviter.mention} (code `{used_invite.code}`)",
            inline=False,
        )
    embed.set_footer(text=f"Nous sommes maintenant {member.guild.member_count} membres.")
    return embed


def goodbye_embed(member: discord.Member) -> discord.Embed:
    embed = discord.Embed(
        title="👋 Au revoir !",
        description=(
            f"**{member.display_name}** vient de quitter le serveur. 😢\n"
            "On espère te revoir bientôt !"
        ),
        color=0xE74C3C,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text=f"Nous sommes maintenant {member.guild.member_count} membres.")
    return embed


class WelcomeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join_tracked(self, member: discord.Member, used_invite: discord.Invite | None):
        channel = await settings.configured_channel(member.guild, 'welcome_channel')
        if channel is None:
            logger.warning(f"Welcome channel {settings.get('welcome_channel')} not found")
            return

        embed = welcome_embed(member, used_invite)

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            logger.error(f"Missing permissions to send welcome message in channel {channel.id}")
        except Exception as e:
            logger.error(f"Failed to send welcome message: {e}")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return

        channel = await settings.configured_channel(member.guild, 'welcome_channel')
        if channel is None:
            logger.warning(f"Welcome channel {settings.get('welcome_channel')} not found")
            return

        embed = goodbye_embed(member)

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            logger.error(f"Missing permissions to send goodbye message in channel {channel.id}")
        except Exception as e:
            logger.error(f"Failed to send goodbye message: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(WelcomeCog(bot))
