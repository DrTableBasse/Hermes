"""Contestation d'une sanction : ouverture du ticket, décision du staff."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import discord

from utils.moderation import appeal_store as store
from utils.moderation import automod_actions, automod_store
from utils.core.database import db_manager, warn_manager
from utils.core.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

_DOSSIER_DAYS = 30
_DOSSIER_LINES = 10


@dataclass
class OpenResult:
    status: str  # opened | already | nothing (rien à contester) | failed
    channel: Optional[discord.abc.GuildChannel] = None


async def _dossier(guild_id: int, member) -> discord.Embed:
    lines = []
    for w in list(await warn_manager.get_user_warns(member.id))[:_DOSSIER_LINES]:
        lines.append(f"• Avertissement : {w['reason']}")
    for r in await automod_store.recent_infractions(guild_id, member.id, _DOSSIER_DAYS, _DOSSIER_LINES):
        lines.append(f"• Automod : {r['reason']}")
    return hermes_embed(
        title=f"Dossier de {member.display_name}",
        description="\n".join(lines)[:4000] or "Aucune sanction enregistrée.",
        color=Colors.ORANGE,
    )


async def has_something_to_appeal(guild_id: int, user_id: int) -> bool:
    """Un avertissement, une infraction automod récente, un cas ouvert ou une sanction du staff."""
    if await warn_manager.get_user_warns(user_id):
        return True
    if await automod_store.get_open_case(guild_id, user_id):
        return True
    if await automod_store.recent_infractions(guild_id, user_id, _DOSSIER_DAYS, 1):
        return True
    return bool(await db_manager.fetchval(
        "SELECT 1 FROM audit_events WHERE kind = 'sanction' AND target_id = $1 "
        "AND occurred_at > NOW() - make_interval(days => $2) LIMIT 1", user_id, _DOSSIER_DAYS))


async def open_appeal_for(bot, guild: discord.Guild, member: discord.Member, reason: str) -> OpenResult:
    if await store.get_open(guild.id, member.id):
        return OpenResult("already")
    if not await has_something_to_appeal(guild.id, member.id):
        return OpenResult("nothing")
    tickets = bot.get_cog("Tickets")
    if tickets is None:
        logger.error("Cog Tickets absent : contestation non ouverte pour %s", member.id)
        return OpenResult("failed")
    created = await tickets.create_ticket_channel(
        guild, member, "Contestation", reason,
        extra_embeds=[await _dossier(guild.id, member)], view=AppealView(bot),
        prefix="contestation",
    )
    if created is None:
        return OpenResult("failed")
    channel, _number = created
    if await store.open_appeal(guild.id, member.id, channel.id, reason) is None:
        try:
            await channel.delete(reason="Contestation en double")
        except discord.HTTPException:
            logger.warning("Salon de contestation en double non supprimé : %s", channel.id)
        return OpenResult("already")
    return OpenResult("opened", channel)


async def decide_appeal(bot, guild: discord.Guild, appeal, *, accept: bool, by: str) -> bool:
    """Tranche ; une acceptation lève le mute automod ouvert. Faux si déjà tranchée."""
    if not await store.decide(appeal["id"], "accepted" if accept else "rejected", by):
        return False
    if accept:
        try:
            case = await automod_store.get_open_case(guild.id, appeal["user_id"])
            if case is not None:
                await automod_actions.lift_case(bot, guild, case["id"], by)
        except Exception:
            # La levée a échoué : la contestation redevient ouverte pour un nouvel essai.
            await store.reopen(appeal["id"])
            raise
    member = await automod_actions.find_member(guild, appeal["user_id"])
    if member is not None:
        text = ("Ta contestation a été **acceptée** : tes infractions automod ne comptent plus."
                if accept else "Ta contestation a été **refusée** par le staff.")
        try:
            await member.send(embed=hermes_embed(
                title="Contestation", description=f"{text}\nServeur : {guild.name}",
                color=Colors.GREEN if accept else Colors.RED))
        except (discord.Forbidden, discord.HTTPException):
            pass
    return True


class AppealView(discord.ui.View):
    """Boutons du ticket de contestation (persistants), réservés au staff."""

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def _decide(self, interaction: discord.Interaction, accept: bool):
        if not automod_actions.is_staff(interaction.user):
            await interaction.response.send_message("Réservé au staff.", ephemeral=True)
            return
        appeal = await store.get_by_channel(interaction.channel.id)
        if appeal is None or appeal["status"] != "open":
            await interaction.response.send_message("Cette contestation est déjà tranchée.", ephemeral=True)
            return
        try:
            done = await decide_appeal(self.bot, interaction.guild, appeal, accept=accept,
                                       by=interaction.user.display_name)
        except Exception:
            logger.exception("Décision de la contestation %s non exécutée", appeal["id"])
            await interaction.response.send_message(
                "Le mute n'a pas pu être levé : la contestation reste ouverte, réessaie ou utilise /automod cas-lever.",
                ephemeral=True)
            return
        await interaction.response.send_message(
            ("Contestation acceptée." if accept else "Contestation refusée.") if done else "Déjà tranchée.",
            ephemeral=not done)

    @discord.ui.button(label="Accepter", style=discord.ButtonStyle.success, custom_id="appeal:accept")
    async def btn_accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._decide(interaction, True)

    @discord.ui.button(label="Refuser", style=discord.ButtonStyle.danger, custom_id="appeal:reject")
    async def btn_reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._decide(interaction, False)
