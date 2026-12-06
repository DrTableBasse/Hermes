"""Événements : boucle d'une minute, écouteurs vocaux et commandes ``/evenement`` (tous les membres)."""
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.community import community_events as ce, community_events_flow as flow
from utils.access.command_manager import command_enabled
from utils.community.community_events_views import ExtendButton, SignupButton

logger = logging.getLogger(__name__)


class CommunityEvents(commands.Cog):
    evenement = app_commands.Group(name="evenement", description="Événements du serveur",
                                   guild_only=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(SignupButton, ExtendButton)
        self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    @tasks.loop(minutes=1)
    async def loop(self):
        # Sans la liste complète des membres, les présences et les MP seraient faux.
        guild = self.bot.get_guild(int(os.getenv("GUILD_ID", "0") or "0"))
        if guild is None or guild.unavailable or not guild.chunked:
            return
        try:
            await flow.tick(guild)
        except Exception as e:
            logger.error("Passage des événements : %s", e, exc_info=True)

    @loop.before_loop
    async def before_loop(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        await flow.voice_change(member, before.channel, after.channel)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if channel.type == discord.ChannelType.voice:
            await flow.channel_deleted(channel.guild, channel.id)

    # Droits et limites sont vérifiés par le flux (membre : ses événements et ses quotas ; staff : tout).
    @staticmethod
    async def _defer(interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

    @staticmethod
    async def _answer(interaction: discord.Interaction, result: dict, done: str) -> None:
        message = done.format(**result) if result["status"] == "ok" else result["error"]
        await interaction.followup.send(message, ephemeral=True)

    @evenement.command(name="creer", description="Créer un événement")
    @app_commands.describe(titre="Titre", date="JJ/MM ou JJ/MM/AAAA", heure="Heure de Paris, ex. 21:00",
                           duree="Durée en minutes", description="Description", places="Places (vide : sans limite)",
                           jeu="Jeu concerné")
    @command_enabled()
    async def creer(self, interaction: discord.Interaction, titre: app_commands.Range[str, 1, 100], date: str,
                    heure: str, duree: app_commands.Range[int, 15, 240],
                    description: app_commands.Range[str, 0, 1000] = "",
                    places: app_commands.Range[int, 1, 99] | None = None, jeu: str | None = None):
        await self._defer(interaction)
        starts_at = ce.parse_when(date, heure, discord.utils.utcnow())
        if starts_at is None:
            await interaction.followup.send("Date ou heure illisible (ex. 12/12 et 21:00).", ephemeral=True)
            return
        result = await flow.create(interaction.guild, interaction.user.id, title=titre, description=description,
                                   game_key=jeu, starts_at=starts_at, minutes=duree, capacity=places)
        await self._answer(interaction, result, "✅ Événement n° {id} publié.")

    @evenement.command(name="modifier", description="Modifier un événement à venir")
    @app_commands.describe(evenement="L'événement", titre="Nouveau titre", date="JJ/MM ou JJ/MM/AAAA",
                           heure="Heure de Paris", duree="Durée en minutes", description="Description",
                           places="Places (0 : sans limite)")
    @command_enabled()
    async def modifier(self, interaction: discord.Interaction, evenement: int,
                       titre: app_commands.Range[str, 1, 100] | None = None, date: str | None = None,
                       heure: str | None = None, duree: app_commands.Range[int, 15, 240] | None = None,
                       description: app_commands.Range[str, 0, 1000] | None = None,
                       places: app_commands.Range[int, 0, 99] | None = None):
        await self._defer(interaction)
        changes = {k: v for k, v in (("title", titre), ("minutes", duree), ("description", description))
                   if v is not None}
        if places is not None:
            changes["capacity"] = places or None
        if date or heure:
            event = await ce.get(evenement)
            if event is None:
                await interaction.followup.send("Introuvable : choisis dans la liste proposée.", ephemeral=True)
                return
            current = event["starts_at"].astimezone(ce.PARIS)
            starts_at = ce.parse_when(date or f"{current:%d/%m/%Y}", heure or f"{current:%H:%M}",
                                      discord.utils.utcnow())
            if starts_at is None:
                await interaction.followup.send("Date ou heure illisible (ex. 12/12 et 21:00).", ephemeral=True)
                return
            changes["starts_at"] = starts_at
        result = await flow.modify(interaction.guild, evenement, changes, actor_id=interaction.user.id)
        await self._answer(interaction, result, "✅ Événement n° {id} modifié.")

    @evenement.command(name="annuler", description="Annuler un événement")
    @app_commands.describe(evenement="L'événement")
    @command_enabled()
    async def annuler(self, interaction: discord.Interaction, evenement: int):
        await self._defer(interaction)
        result = await flow.cancel(interaction.guild, evenement, actor_id=interaction.user.id)
        await self._answer(interaction, result, "✅ Événement n° {id} annulé, les inscrits sont prévenus.")

    @modifier.autocomplete("evenement")
    @annuler.autocomplete("evenement")
    async def event_choices(self, interaction: discord.Interaction, current: str):
        needle = current.lower()
        staff = await ce.has_events_right(interaction.user)  # un membre ne voit que ses événements
        return [app_commands.Choice(name=f"n° {e['id']} · {e['title']}"[:100], value=e["id"])
                for e in await ce.choices(None if staff else interaction.user.id)
                if needle in e["title"].lower()][:25]

    @creer.autocomplete("jeu")
    async def game_choices(self, interaction: discord.Interaction, current: str):
        needle = current.lower()
        return [app_commands.Choice(name=g["name"][:100], value=g["key"])
                for g in await ce.games() if needle in g["name"].lower()][:25]


async def setup(bot: commands.Bot):
    await bot.add_cog(CommunityEvents(bot))
