"""Décision du staff sur un compte signalé : approuver ou exclure (boutons et site)."""
from __future__ import annotations

import logging

import discord

from utils.moderation import automod_actions
from utils.moderation import member_check_store as store

logger = logging.getLogger(__name__)


async def decide_check(guild: discord.Guild, check, *, kick: bool, by: str) -> str:
    """Renvoie ``approved``, ``kicked``, ``left`` (déjà parti), ``already`` (déjà tranché)
    ou ``failed`` (exclusion impossible).

    La décision est écrite AVANT l'exclusion : l'événement de départ que déclenche le kick
    trouve alors la ligne déjà tranchée et ne la marque pas « partie ».
    """
    if not kick:
        return "approved" if await store.decide(check["id"], "approved", by) else "already"
    try:
        member = await automod_actions.find_member(guild, check["user_id"])
    except discord.HTTPException:
        logger.exception("Membre %s introuvable (erreur API)", check["user_id"])
        return "failed"
    if member is None:
        return "left" if await store.decide(check["id"], "left", by) else "already"
    if not await store.decide(check["id"], "kicked", by):
        return "already"
    try:
        await member.kick(reason=f"Vérification des nouveaux ({by})")
    except (discord.Forbidden, discord.HTTPException):
        await store.reopen(check["id"])
        return "failed"
    return "kicked"
