import discord
from discord import app_commands
from discord.ext import commands
from utils.access.command_manager import CommandStatusManager, toggleable_names
from utils.core.decorators import administration_only
from utils.core.embed_style import hermes_embed, Colors


class CommandManagementCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _known_command(self, interaction: discord.Interaction, command_name: str) -> str | None:
        """Nom complet normalisé, ou ``None`` après avoir répondu que la commande est inconnue."""
        name = " ".join(command_name.lstrip("/ ").split()).lower()
        tree = self.bot.tree
        known = toggleable_names([*tree.get_commands(), *tree.get_commands(guild=interaction.guild)])
        if name in known:
            return name
        close = sorted(k for k in known if name in k.split())
        hint = " Essayez : " + ", ".join(f"`/{k}`" for k in close) + "." if close else ""
        await interaction.response.send_message(
            embed=hermes_embed(description=f"❌ `/{name}` est inconnue ou non désactivable.{hint}",
                               color=Colors.RED),
            ephemeral=True,
        )
        return None

    @app_commands.command(name="enable-command", description="Activer une commande")
    @administration_only()
    async def enable_command(self, interaction: discord.Interaction, command_name: str):
        command_name = await self._known_command(interaction, command_name)
        if command_name is None:
            return
        await CommandStatusManager.set(command_name, True, interaction.guild_id,
                                       actor_name=interaction.user.display_name)
        await interaction.response.send_message(
            embed=hermes_embed(description=f"✅ Commande `/{command_name}` activée.", color=Colors.GREEN),
            ephemeral=True,
        )

    @app_commands.command(name="disable-command", description="Désactiver une commande")
    @administration_only()
    async def disable_command(self, interaction: discord.Interaction, command_name: str):
        command_name = await self._known_command(interaction, command_name)
        if command_name is None:
            return
        await CommandStatusManager.set(command_name, False, interaction.guild_id,
                                       actor_name=interaction.user.display_name)
        await interaction.response.send_message(
            embed=hermes_embed(description=f"❌ Commande `/{command_name}` désactivée.", color=Colors.ORANGE),
            ephemeral=True,
        )

    @app_commands.command(name="commands-status", description="Afficher le statut de toutes les commandes")
    @administration_only()
    async def commands_status(self, interaction: discord.Interaction):
        statuses = await CommandStatusManager.get_all(interaction.guild_id)
        if not statuses:
            await interaction.response.send_message(
                embed=hermes_embed(description="Aucune commande enregistrée.", color=Colors.GREY),
                ephemeral=True,
            )
            return

        enabled = [f"✅ `/{k}`" for k, v in sorted(statuses.items()) if v]
        disabled = [f"❌ `/{k}`" for k, v in sorted(statuses.items()) if not v]

        embed = hermes_embed(
            title="⚙️  Statut des commandes",
            color=Colors.BLUE,
        )
        if enabled:
            embed.add_field(name=f"Activées ({len(enabled)})", value="\n".join(enabled), inline=True)
        if disabled:
            embed.add_field(name=f"Désactivées ({len(disabled)})", value="\n".join(disabled), inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(CommandManagementCog(bot))
