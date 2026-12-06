"""Actions de l'automod sur un cas : ouverture (mute + ticket), levée du mute, expulsion.

Partagées par les boutons du ticket, ``/automod`` et l'API interne du bot.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional, Sequence

import discord

from utils.moderation import automod_audit, automod_store
from utils.core import settings
from utils.moderation.automod_rules import AutomodConfig
from utils.core.database import warn_manager
from utils.core.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

_locks: dict[tuple[int, int], asyncio.Lock] = {}
_DOSSIER_LINES = 25


def _lock_for(guild_id: int, user_id: int) -> asyncio.Lock:
    return _locks.setdefault((guild_id, user_id), asyncio.Lock())


def is_staff(member) -> bool:
    if member.guild_permissions.administrator:
        return True
    staff_ids = {r.id for r in settings.get_roles(member.guild, "staff_roles")}
    return any(r.id in staff_ids for r in member.roles)


async def _set_voice_mute(member, muted: bool) -> None:
    if getattr(member, "voice", None) is None:
        return
    try:
        await member.edit(mute=muted)
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        logger.warning("Micro serveur (%s) impossible pour %s", muted, member.id)


def _dossier_embed(member, rows) -> discord.Embed:
    lines = []
    for r in list(rows)[:_DOSSIER_LINES]:
        when = f" — <t:{int(r['created_at'].timestamp())}:R>" if r["created_at"] else ""
        where = f" — <#{r['channel_id']}>" if r["channel_id"] else ""
        lines.append(f"• {r['reason']}{where}{when}")
    return hermes_embed(
        title=f"Dossier automod — {member.display_name}",
        description="\n".join(lines) or "Aucune infraction détaillée.",
        color=Colors.RED,
    )


async def find_member(guild: discord.Guild, user_id: int) -> Optional[discord.Member]:
    """Membre du serveur (cache, puis API) ; ``None`` seulement s'il est vraiment parti."""
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.NotFound:
        return None


async def release_mute(guild: discord.Guild, member: discord.Member, cfg: AutomodConfig,
                       locked_channel_ids: Sequence[int] = ()) -> None:
    """Retire le rôle de mute, le micro serveur et les verrous de salons ; chaque échec est toléré."""
    await automod_audit.unlock_member(guild, member, locked_channel_ids)
    role = guild.get_role(cfg.mute_role_id) if cfg.mute_role_id else None
    if role is not None:
        try:
            await member.remove_roles(role, reason="Automod : mute levé")
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            logger.warning("Rôle de mute non retiré de %s", member.id)
    await _set_voice_mute(member, False)


async def open_case_for_member(bot, guild: discord.Guild, member: discord.Member,
                               cfg: AutomodConfig) -> Optional[int]:
    """Mute le membre et ouvre le ticket de dossier ; ``None`` si un cas est déjà ouvert."""
    async with _lock_for(guild.id, member.id):
        if await automod_store.get_open_case(guild.id, member.id):
            return None

        role = guild.get_role(cfg.mute_role_id) if cfg.mute_role_id else None
        if role is not None:
            try:
                await member.add_roles(role, reason="Automod : seuil d'infractions atteint")
            except (discord.Forbidden, discord.HTTPException):
                logger.warning("Rôle de mute non posé sur %s", member.id)
        await _set_voice_mute(member, True)
        locked: list[int] = []
        if role is not None:
            try:
                gaps = await automod_audit.run_audit(guild, role.id, cfg.audit_excluded_category_ids)
                locked = await automod_audit.lock_member(guild, member, gaps)
            except Exception:
                logger.exception("Verrous de salons impossibles pour %s", member.id)

        tickets = bot.get_cog("Tickets")
        if tickets is None:
            logger.error("Cog Tickets absent : cas automod non ouvert pour %s", member.id)
            await release_mute(guild, member, cfg, locked)
            return None
        try:
            rows = await automod_store.recent_infractions(guild.id, member.id, cfg.strike_window_days)
            result = await tickets.create_ticket_channel(
                guild, member,
                f"Automod — {len(rows)} infractions en {cfg.strike_window_days} j",
                "Le seuil d'infractions de l'automod est atteint. Le staff examine le dossier ci-dessous ; "
                "tu peux t'expliquer dans ce salon.",
                extra_embeds=[_dossier_embed(member, rows)],
                view=CaseView(bot),
                prefix="automod",
            )
            if result is None:
                raise RuntimeError("ticket non créé")
            channel, _ = result
            case_id = await automod_store.open_case(guild.id, member.id, channel.id, locked)
        except Exception:
            # Pas de cas = personne ne pourrait lever le mute : on le retire plutôt que de laisser un orphelin.
            logger.exception("Ouverture du cas automod impossible pour %s : mute retiré", member.id)
            await release_mute(guild, member, cfg, locked)
            return None
        try:
            await member.send(embed=hermes_embed(
                title="Tu as été mis en retrait",
                description=(f"Tu as atteint {cfg.strike_threshold} infractions. Tu ne peux écrire que dans "
                             f"{channel.mention} en attendant la décision du staff."),
                color=Colors.RED,
            ))
        except (discord.Forbidden, discord.HTTPException):
            pass  # DM fermés : le mute et le ticket existent quand même
        return case_id


async def _open_case(guild: discord.Guild, case_id: int):
    """``(cas, membre ou None)`` si le cas existe et est ouvert, sinon ``None``."""
    case = await automod_store.get_case(case_id)
    if case is None or case["status"] != "open":
        return None
    return case, await find_member(guild, case["user_id"])


async def lift_case(bot, guild: discord.Guild, case_id: int, moderator: str) -> bool:
    found = await _open_case(guild, case_id)
    if found is None:
        return False
    case, member = found
    if member is not None:
        await release_mute(guild, member, await automod_store.load_config(guild.id),
                           case["locked_channel_ids"] or ())
    await automod_store.close_case(case_id, moderator, "lifted")
    channel = guild.get_channel(case["ticket_channel_id"]) if case["ticket_channel_id"] else None
    if channel is not None:
        try:
            await channel.send(f"🔊 Mute levé par **{moderator}**.")
        except (discord.Forbidden, discord.HTTPException):
            pass
    return True


async def kick_case(bot, guild: discord.Guild, case_id: int, moderator: str) -> bool:
    found = await _open_case(guild, case_id)
    if found is None:
        return False
    case, member = found
    if member is not None:
        await automod_audit.unlock_member(guild, member, case["locked_channel_ids"] or ())
        try:
            await member.kick(reason=f"Automod : décision de {moderator}")
        except discord.NotFound:
            pass  # déjà parti
        except (discord.Forbidden, discord.HTTPException):
            logger.warning("Expulsion de %s refusée", member.id)
            return False
    await automod_store.close_case(case_id, moderator, "kicked")
    return True


class CaseView(discord.ui.View):
    """Boutons du ticket de dossier (persistants), réservés au staff."""

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def _guard(self, interaction: discord.Interaction):
        if not is_staff(interaction.user):
            await interaction.response.send_message("Réservé au staff.", ephemeral=True)
            return None
        case = await automod_store.get_case_by_channel(interaction.channel.id)
        if case is None or case["status"] != "open":
            await interaction.response.send_message("Ce cas est déjà décidé.", ephemeral=True)
            return None
        return case

    @discord.ui.button(label="Lever le mute", style=discord.ButtonStyle.success, custom_id="automod:lift")
    async def btn_lift(self, interaction: discord.Interaction, button: discord.ui.Button):
        case = await self._guard(interaction)
        if case is None:
            return
        ok = await lift_case(self.bot, interaction.guild, case["id"], interaction.user.display_name)
        await interaction.response.send_message("Mute levé." if ok else "Action impossible.", ephemeral=not ok)

    @discord.ui.button(label="Avertir", style=discord.ButtonStyle.primary, custom_id="automod:warn")
    async def btn_warn(self, interaction: discord.Interaction, button: discord.ui.Button):
        case = await self._guard(interaction)
        if case is None:
            return
        await warn_manager.add_warn(case["user_id"], "Automod : infractions répétées", interaction.user.id)
        await interaction.response.send_message("Avertissement enregistré.", ephemeral=True)

    @discord.ui.button(label="Exclure", style=discord.ButtonStyle.danger, custom_id="automod:kick")
    async def btn_kick(self, interaction: discord.Interaction, button: discord.ui.Button):
        case = await self._guard(interaction)
        if case is None:
            return
        ok = await kick_case(self.bot, interaction.guild, case["id"], interaction.user.display_name)
        await interaction.response.send_message("Membre exclu." if ok else "Exclusion impossible.",
                                                ephemeral=not ok)
