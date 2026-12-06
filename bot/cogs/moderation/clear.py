import discord
from discord import app_commands
from discord.ext import commands
from utils.moderation.audit_events import record
from utils.access.command_manager import command_enabled
from utils.core.decorators import administration_only
from utils.core.logging import log_command
from utils.core.embed_style import hermes_embed, Colors


class ClearCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="clear", description="Supprimer des messages en masse")
    @administration_only()
    @command_enabled(guild_specific=True)
    @log_command()
    async def clear(self, interaction: discord.Interaction, amount: int):
        if amount < 1 or amount > 100:
            await interaction.response.send_message(
                embed=hermes_embed(description="❌ Entrez un nombre entre **1** et **100**.", color=Colors.RED),
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount)
        await record(
            kind="sanction", action="clear", source="hermes",
            actor_id=interaction.user.id, actor_name=interaction.user.display_name,
            channel_id=interaction.channel.id, channel_name=getattr(interaction.channel, "name", None),
            details={"count": len(deleted)},
        )
        await interaction.followup.send(
            embed=hermes_embed(
                description=f"🗑️ **{len(deleted)}** message{'s' if len(deleted) > 1 else ''} supprimé{'s' if len(deleted) > 1 else ''}.",
                color=Colors.GREEN,
            ),
            ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(ClearCog(bot))
