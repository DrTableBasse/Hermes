import discord
from discord import app_commands
from discord.ext import commands
from utils import settings
from utils.command_manager import command_enabled
from utils.logging import log_confession
from utils.embed_style import hermes_embed, Colors


def confession_embed(message: str) -> discord.Embed:
    return hermes_embed(
        title="🤫  Confession anonyme",
        description=f">>> {message}",
        color=Colors.PURPLE,
        footer_extra="Utilise /confess pour envoyer la tienne",
    )


class ConfessCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="confess", description="Confesser sans afficher ton nom (les administrateurs peuvent retrouver l’auteur)")
    @command_enabled(guild_specific=True)
    async def confess(self, interaction: discord.Interaction, message: str):
        if not settings.get('confession_channel'):
            await interaction.response.send_message(
                embed=hermes_embed(description="❌ Canal de confession non configuré.", color=Colors.RED),
                ephemeral=True,
            )
            return

        channel = await settings.configured_channel(interaction.guild, 'confession_channel')
        if not channel:
            await interaction.response.send_message(
                embed=hermes_embed(description="❌ Canal de confession introuvable.", color=Colors.RED),
                ephemeral=True,
            )
            return

        await channel.send(embed=confession_embed(message))
        await interaction.response.send_message(
            embed=hermes_embed(description="✅ Confession publiée sans ton nom. Seuls les administrateurs peuvent en retrouver l’auteur.", color=Colors.GREEN),
            ephemeral=True,
        )
        await log_confession(self.bot, interaction.user.id, message)


async def setup(bot):
    await bot.add_cog(ConfessCog(bot))
