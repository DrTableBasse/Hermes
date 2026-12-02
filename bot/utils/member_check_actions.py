"""Décision du staff sur un compte signalé : approuver ou exclure (boutons et site)."""
from __future__ import annotations

import discord

from utils import automod_actions
from utils import member_check_store as store


async def decide_check(guild: discord.Guild, check, *, kick: bool, by: str) -> str:
    """Renvoie ``approved``, ``kicked``, ``left`` (déjà parti) ou ``failed`` (exclusion refusée)."""
    if not kick:
        await store.decide(check["id"], "approved", by)
        return "approved"
    member = await automod_actions.find_member(guild, check["user_id"])
    if member is None:
        await store.decide(check["id"], "left", by)
        return "left"
    try:
        await member.kick(reason=f"Vérification des nouveaux ({by})")
    except (discord.Forbidden, discord.HTTPException):
        return "failed"
    await store.decide(check["id"], "kicked", by)
    return "kicked"
