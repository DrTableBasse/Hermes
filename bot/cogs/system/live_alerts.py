"""Alertes live : commandes ``/alerte-live`` (administration) et passages Twitch (2 min) / YouTube (10 min)."""
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils import live_alerts as live
from utils.command_manager import command_enabled
from utils.decorators import administration_only

logger = logging.getLogger(__name__)

PLATFORM_CHOICES = [app_commands.Choice(name="Twitch", value="twitch"), app_commands.Choice(name="YouTube", value="youtube")]
LABELS = {"twitch": "Twitch", "youtube": "YouTube"}


class LiveAlerts(commands.Cog):
    alerte_live = app_commands.Group(name="alerte-live", description="Alertes Twitch et YouTube", guild_only=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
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

    @alerte_live.command(name="ajouter", description="Prévenir un salon quand une chaîne est en live ou publie")
    @app_commands.describe(plateforme="Twitch ou YouTube", chaine="Pseudo Twitch, ou adresse / identifiant UC… de la chaîne YouTube",
                           salon="Salon où poster l'alerte", role="Rôle à mentionner (facultatif)")
    @app_commands.choices(plateforme=PLATFORM_CHOICES)
    @command_enabled()
    @administration_only()
    async def ajouter(self, interaction: discord.Interaction, plateforme: app_commands.Choice[str], chaine: str,
                      salon: discord.TextChannel, role: discord.Role | None = None):
        await interaction.response.defer(ephemeral=True)
        platform = plateforme.value
        if platform == "twitch":
            if not await live.twitch_configured():
                await interaction.followup.send("Twitch n'est pas configuré : saisis les clés sur le site, page Réglages.", ephemeral=True)
                return
            login = live.parse_twitch(chaine)
            user = await live.twitch_user(login) if login else None
            if user is None:
                await interaction.followup.send("Chaîne Twitch introuvable.", ephemeral=True)
                return
            external_id, name = user["login"].lower(), user["display_name"]
        else:
            parsed = live.parse_youtube(chaine)
            if parsed and parsed[0] == "handle" and not live.youtube_handle_supported():
                await interaction.followup.send(
                    "Colle l'adresse de la chaîne au format youtube.com/channel/UC… (sur YouTube : À propos > Partager "
                    "la chaîne > Copier l'ID de la chaîne) : un @pseudo ne se résout pas sans clé YouTube.", ephemeral=True)
                return
            found = await live.youtube_resolve(*parsed) if parsed else None
            if found is None:
                await interaction.followup.send("Chaîne YouTube introuvable (adresse youtube.com/channel/UC… ou identifiant UC…).", ephemeral=True)
                return
            external_id, name = found
        if role is not None and (role.is_default() or role.permissions.administrator):
            await interaction.followup.send("Ce rôle ne peut pas être mentionné par une alerte.", ephemeral=True)
            return
        source_id = await live.add_source(interaction.guild.id, platform, external_id, name, salon.id,
                                          role.id if role else None, interaction.user.id)
        if source_id is None:
            await interaction.followup.send("Cette chaîne est déjà suivie dans ce salon.", ephemeral=True)
            return
        await interaction.followup.send(f"✅ Alerte n° {source_id} : {LABELS[platform]} · **{name}** → {salon.mention}.",
                                        ephemeral=True)

    @alerte_live.command(name="retirer", description="Supprimer une alerte")
    @app_commands.describe(numero="Numéro de l'alerte (voir /alerte-live liste)")
    @command_enabled()
    @administration_only()
    async def retirer(self, interaction: discord.Interaction, numero: int):
        removed = await live.remove_source(numero)
        await interaction.response.send_message(f"Alerte n° {numero} supprimée." if removed else "Alerte introuvable.",
                                                ephemeral=True)

    @alerte_live.command(name="liste", description="Voir les alertes en place")
    @command_enabled()
    @administration_only()
    async def liste(self, interaction: discord.Interaction):
        rows = await live.sources()
        text = "\n".join(
            f"n° {r['id']} · {LABELS[r['platform']]} · **{r['display_name']}** → <#{r['discord_channel_id']}>"
            + (f" · <@&{r['ping_role_id']}>" if r["ping_role_id"] else "") for r in rows) or "Aucune alerte."
        await interaction.response.send_message(text[:1900], ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())


async def setup(bot):
    await bot.add_cog(LiveAlerts(bot))
