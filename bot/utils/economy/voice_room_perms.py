"""Permissions d'un salon vocal loué.

Une permission accordée à un membre l'emporte sur les refus de ses rôles : le locataire et ses
invités ne reçoivent jamais que « voir » et « se connecter », pour que le mute reste opérant.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import replace

import discord

from utils.moderation import automod_rules
from utils.core import settings
from utils.moderation.automod_actions import is_staff

RENAME_LIMIT, RENAME_WINDOW = 2, 600  # limite de Discord sur les renommages de salon


def _copy(overwrite: discord.PermissionOverwrite) -> discord.PermissionOverwrite:
    return discord.PermissionOverwrite.from_pair(*overwrite.pair())


def _access() -> discord.PermissionOverwrite:
    return discord.PermissionOverwrite(view_channel=True, connect=True)


def staff_roles(guild) -> list:
    return list(settings.get_roles(guild, "staff_roles"))


def base_overwrites(guild, category, mute_role) -> dict:
    """Celles de la catégorie, plus l'accès du bot et du staff, et le refus du rôle mute."""
    inherited = category.overwrites if category is not None else {}
    result = {target: _copy(ow) for target, ow in inherited.items()}
    for target in [guild.me, *staff_roles(guild)]:
        result.setdefault(target, discord.PermissionOverwrite()).update(view_channel=True, connect=True)
    result[guild.me].update(send_messages=True)
    if mute_role is not None:
        result.setdefault(mute_role, discord.PermissionOverwrite()).update(send_messages=False, speak=False)
    return result


def is_locked(channel, renter) -> bool:
    return channel.overwrites_for(renter).connect is True


def protected(renter, target) -> bool:
    """Ni expulsable ni bloquable."""
    return target.id == renter.id or target.bot or is_staff(target)


async def lock(guild, channel, renter) -> None:
    staff = {r.id for r in staff_roles(guild)}
    overwrites = {t: _copy(ow) for t, ow in channel.overwrites.items()}
    overwrites.setdefault(guild.default_role, discord.PermissionOverwrite())
    for target, overwrite in overwrites.items():
        if guild.get_role(target.id) is None or target.id in staff:
            continue
        if target.id == guild.default_role.id or overwrite.connect:
            overwrite.connect = False
    overwrites[renter] = _access()
    await channel.edit(overwrites=overwrites, reason="Salon verrouillé par son locataire")


async def unlock(guild, channel, renter, mute_role) -> None:
    """Rôles remis comme à la création ; les invités et les bloqués restent."""
    overwrites = base_overwrites(guild, channel.category, mute_role)
    for target, overwrite in channel.overwrites.items():
        if guild.get_role(target.id) is None and target.id not in (renter.id, guild.me.id):
            overwrites[target] = _copy(overwrite)
    await channel.edit(overwrites=overwrites, reason="Salon rouvert par son locataire")


async def invite(channel, member) -> None:
    await channel.set_permissions(member, overwrite=_access(), reason="Invité par le locataire")


async def expel(channel, renter, target) -> bool:
    if protected(renter, target):
        return False
    voice = getattr(target, "voice", None)
    if voice is not None and voice.channel is not None and voice.channel.id == channel.id:
        await target.move_to(None, reason="Expulsé par le locataire")
    return True


async def block(channel, renter, target) -> bool:
    if protected(renter, target):
        return False
    await channel.set_permissions(target, overwrite=discord.PermissionOverwrite(connect=False),
                                  reason="Bloqué par le locataire")
    await expel(channel, renter, target)
    return True


async def unblock(channel, member) -> None:
    if channel.overwrites_for(member).connect is False:
        await channel.set_permissions(member, overwrite=None, reason="Débloqué par le locataire")


async def revoke_allows(channel, member, *, keep_view: bool = False) -> None:
    """Retire une autorisation propre (mute) sans lever un blocage.

    `keep_view` (le locataire) : « voir » reste, sans « se connecter » ; c'est ce qui dit, à la levée,
    qu'il avait son accès à lui (salon verrouillé)."""
    if channel.overwrites_for(member).connect:
        left = discord.PermissionOverwrite(view_channel=True) if keep_view else None
        await channel.set_permissions(member, overwrite=left, reason="Membre muté")


async def restore_renter(channel, renter) -> None:
    """Mute levé : rend « se connecter » au locataire marqué par `revoke_allows`."""
    overwrite = channel.overwrites_for(renter)
    if overwrite.view_channel and overwrite.connect is None:
        await channel.set_permissions(renter, overwrite=_access(), reason="Mute levé")


def rename_problem(cfg, name: str) -> str | None:
    name = name.strip()
    if not 1 <= len(name) <= 80:
        return "Le nom doit faire entre 1 et 80 caractères."
    if "@" in name:
        return "Pas de mention dans le nom du salon."
    strict = replace(cfg, enabled=True, words_enabled=True, invites_enabled=True)
    if automod_rules.check_message(strict, name, 0):
        return "Ce nom n'est pas autorisé."
    return None


class RenameLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock, self._seen = clock, {}

    def allow(self, channel_id: int) -> bool:
        now, seen = self._clock(), self._seen.setdefault(channel_id, deque())
        while seen and now - seen[0] >= RENAME_WINDOW:
            seen.popleft()
        if len(seen) >= RENAME_LIMIT:
            return False
        seen.append(now)
        return True
