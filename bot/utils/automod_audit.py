"""Audit et correction des permissions du rôle de mute, salon par salon.

Discord applique les autorisations de rôle APRÈS les refus : si un autre rôle (ex. « Membre »)
autorise l'écriture dans un salon, le refus du rôle de mute n'y change rien. L'audit signale ces
salons (``overridden_by``) ; seuls les refus manquants (``missing``) se corrigent par surcharge.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Collection, Optional, Sequence

import discord

logger = logging.getLogger(__name__)

REQUIRED_DENIES = (
    "send_messages",
    "add_reactions",
    "create_public_threads",
    "create_private_threads",
    "send_messages_in_threads",
    "speak",
)


@dataclass(frozen=True)
class ChannelInfo:
    id: int
    name: str
    # role_id -> (autorisations, refus) de la surcharge du rôle sur ce salon
    role_overwrites: dict[int, tuple[discord.Permissions, discord.Permissions]]
    category_id: Optional[int] = None


@dataclass(frozen=True)
class AuditGap:
    channel_id: int
    name: str
    missing: tuple[str, ...]
    overridden_by: tuple[int, ...]


def audit_mute_role(channels: Sequence[ChannelInfo], role_id: int,
                    ticket_channel_ids: Collection[int] = (),
                    excluded_category_ids: Collection[int] = ()) -> list[AuditGap]:
    gaps: list[AuditGap] = []
    for ch in channels:
        if ch.id in ticket_channel_ids or (ch.category_id is not None and ch.category_id in excluded_category_ids):
            continue
        _, denied = ch.role_overwrites.get(role_id, (discord.Permissions.none(), discord.Permissions.none()))
        missing = tuple(p for p in REQUIRED_DENIES if not getattr(denied, p))
        overriding = tuple(
            rid for rid, (allowed, _) in ch.role_overwrites.items()
            if rid != role_id and any(getattr(allowed, p) for p in REQUIRED_DENIES)
        )
        if missing or overriding:
            gaps.append(AuditGap(ch.id, ch.name, missing, overriding))
    return gaps


def channel_infos(guild: discord.Guild) -> list[ChannelInfo]:
    infos = []
    for ch in guild.channels:
        if isinstance(ch, discord.CategoryChannel):
            continue
        overwrites = {
            target.id: overwrite.pair()
            for target, overwrite in ch.overwrites.items()
            if isinstance(target, discord.Role)
        }
        infos.append(ChannelInfo(ch.id, ch.name, overwrites, getattr(ch, "category_id", None)))
    return infos


async def ticket_channel_ids(guild: discord.Guild) -> set[int]:
    """Salons de tickets : ceux de la catégorie des tickets (le membre y garde l'écriture)."""
    from cogs.system.ticket_manager import DEFAULT_TICKET_CATEGORY_ID
    from utils import settings

    category_id = settings.get_int("ticket_category", DEFAULT_TICKET_CATEGORY_ID)
    return {ch.id for ch in guild.channels if getattr(ch, "category_id", None) == category_id}


async def run_audit(guild: discord.Guild, role_id: int,
                    excluded_category_ids: Collection[int] = ()) -> list[AuditGap]:
    return audit_mute_role(channel_infos(guild), role_id, await ticket_channel_ids(guild),
                           excluded_category_ids)


async def apply_mute_overwrites(guild: discord.Guild, role: discord.Role,
                                gaps: Sequence[AuditGap]) -> list[int]:
    """Refuse au rôle exactement les droits manquants ; les autres surcharges restent intactes."""
    fixed: list[int] = []
    for gap in gaps:
        if not gap.missing:
            continue
        channel = guild.get_channel(gap.channel_id)
        if channel is None:
            continue
        overwrite = channel.overwrites_for(role)
        overwrite.update(**{p: False for p in gap.missing})
        try:
            await channel.set_permissions(role, overwrite=overwrite,
                                          reason="Automod : correction du rôle mute")
        except (discord.Forbidden, discord.HTTPException):
            logger.warning("Correction du rôle mute impossible sur %s", gap.channel_id)
            continue
        fixed.append(gap.channel_id)
    return fixed
