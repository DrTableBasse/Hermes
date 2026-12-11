"""Salon d'essai : réservé au staff, c'est là que partent les messages d'essai du site.

Staff : ``admin_role``, ``mod_role``, ``staff_roles``, les rôles administrateurs de Discord et le rôle propre à Hermes
(pas les autres rôles qu'il porte : des membres peuvent les avoir aussi).
"""
from __future__ import annotations

import discord

from utils import settings

KEY = "test_channel"
SEND_PERMS = ("view_channel", "send_messages", "embed_links", "attach_files")


def staff_roles(guild: discord.Guild) -> set[discord.Role]:
    roles = set(settings.get_roles(guild, "staff_roles"))
    roles.update(r for r in (settings.get_role(guild, "admin_role"), settings.get_role(guild, "mod_role")) if r)
    roles.update(r for r in guild.roles if r.permissions.administrator)
    if guild.self_role is not None:
        roles.add(guild.self_role)
    roles.discard(guild.default_role)  # même réglé comme rôle du staff, @everyone reste tout le monde
    return roles


def private_overwrites(guild: discord.Guild) -> dict:
    """Droits d'un salon d'essai créé par Hermes : personne, sauf le staff et Hermes."""
    overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False)}
    for role in staff_roles(guild):
        overwrites[role] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                       send_messages=True)
    overwrites[guild.me] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                       send_messages=True, embed_links=True, attach_files=True)
    return overwrites


def visibility(guild: discord.Guild, channel) -> tuple[list[str], list[str]]:
    """``(problèmes, remarques)`` : rôles hors staff qui voient le salon, accès donnés à un membre précis."""
    staff = staff_roles(guild)
    problems, notes = [], []
    seen = [r for r in guild.roles if r not in staff and channel.permissions_for(r).view_channel]
    if seen:
        names = ", ".join("@everyone (tout le monde)" if r.is_default() else f"@{r.name}" for r in seen)
        problems.append(f"Le salon n'est pas réservé au staff : visible par {names}. Retire-leur « Voir le salon ».")
    for target, overwrite in channel.overwrites.items():
        if isinstance(target, discord.Role) or overwrite.view_channel is not True or target.id == guild.me.id:
            continue
        notes.append(f"Accès donné en particulier à {getattr(target, 'display_name', target.id)}.")
    return problems, notes
