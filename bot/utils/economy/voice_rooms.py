"""Location des salons vocaux. Les pièces ne bougent que par voice_rent, voice_renew et voice_refund."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import discord

from utils.moderation import automod_store
from utils.economy import shop, voice_room_perms as perms
from utils.core.database import db_manager, voice_manager
from utils.economy.voice_room_controls import dm_view, send_controls

logger = logging.getLogger(__name__)

CategoryType = discord.CategoryChannel
REMINDERS = (2, 24, 48)  # heures avant la suppression, de la plus proche à la plus lointaine
ALWAYS_ALLOWED = ("renew", "abandon")  # même sous mute


async def mute_role_id(guild_id: int):
    return (await automod_store.load_config(guild_id)).mute_role_id


async def is_muted(member) -> bool:
    role_id = await mute_role_id(member.guild.id)
    if any(r.id == role_id for r in member.roles):
        return True
    return bool(await db_manager.fetchval(
        "SELECT 1 FROM automod_cases WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
        member.guild.id, member.id))


async def current(user_id: int):
    return await db_manager.fetchrow(
        "SELECT * FROM voice_rentals WHERE user_id = $1 AND status <> 'ended'", user_id)


async def get(rental_id: int):
    return await db_manager.fetchrow("SELECT * FROM voice_rentals WHERE id = $1", rental_id)


async def _channel(guild, channel_id: int):
    """Le salon, ou `None` s'il n'existe plus. Un salon tout neuf n'est pas encore dans le cache :
    seul Discord peut dire qu'il a disparu (toute autre erreur remonte)."""
    channel = guild.get_channel(channel_id)
    if channel is not None:
        return channel
    try:
        return await guild.fetch_channel(channel_id)
    except discord.NotFound:
        return None


async def refusal(user, rental, action: str) -> str | None:
    """Pourquoi ce membre ne peut pas faire cette action sur cette location (`None` : il peut)."""
    if rental is None or rental["status"] == "ended":
        return "Cette location est terminée."
    if user.id != rental["user_id"]:
        return "Réservé au locataire de ce salon."
    if action not in ALWAYS_ALLOWED and await is_muted(user):
        return "Indisponible tant que tu es mute."
    return None


async def _category(guild):
    category_id = await db_manager.fetchval("SELECT category_id FROM voice_room_config")
    category = guild.get_channel(category_id) if category_id else None
    return category if isinstance(category, CategoryType) else None


async def rent(guild, user_id: int, weeks: int = 1) -> dict:
    """Statuts de voice_rent, plus not_member, muted, no_category et failed (remboursé)."""
    member = guild.get_member(user_id)
    if member is None:
        return {"status": "not_member"}
    if await is_muted(member):
        return {"status": "muted"}
    category = await _category(guild)
    if category is None:
        return {"status": "no_category"}
    item = await db_manager.fetchrow("SELECT id FROM shop_items WHERE kind = 'voice_room' AND enabled")
    if item is None:
        return {"status": "unavailable"}
    infinite = await shop.mark_infinite(member)
    row = await db_manager.fetchrow("SELECT * FROM voice_rent($1, $2, $3)", user_id, item["id"], weeks)
    if row["status"] != "rented":
        return {"status": row["status"]}
    if not await _create(guild, member, category, row["rental_id"]):
        return {"status": "failed"}
    return {"status": "rented", "balance": row["new_balance"], "infinite": bool(infinite)}


async def _create(guild, member, category, rental_id: int) -> bool:
    """Crée le salon payé ; au moindre échec, rembourse."""
    try:
        mute_role = guild.get_role(await mute_role_id(guild.id) or 0)
        channel = await guild.create_voice_channel(
            f"Salon de {member.display_name}"[:100], category=category,
            overwrites=perms.base_overwrites(guild, category, mute_role), reason="Location à la boutique")
    except Exception as e:
        logger.warning("Salon loué impossible à créer pour %s : %s", member.id, e)
        await db_manager.fetchrow("SELECT voice_refund($1)", rental_id)
        return False
    try:
        activated = await db_manager.fetchrow(
            "UPDATE voice_rentals SET status = 'active', channel_id = $2 "
            "WHERE id = $1 AND status = 'pending' RETURNING id", rental_id, channel.id)
    except Exception as e:  # la location reste en attente : la reprise recréera un salon
        logger.error("Salon %s créé mais non enregistré : %s", channel.id, e)
        activated = None
    if activated is None:  # terminée, remboursée ou déjà servie pendant la création : pas d'orphelin
        try:
            await channel.delete(reason="Location annulée pendant la création")
        except discord.HTTPException as e:
            logger.error("Salon orphelin %s à supprimer à la main : %s", channel.id, e)
        return False
    try:
        message = await send_controls(channel, rental_id)
        if message is not None:
            await db_manager.execute(
                "UPDATE voice_rentals SET control_message_id = $2 WHERE id = $1", rental_id, message.id)
    except discord.HTTPException as e:
        logger.warning("Message de contrôle impossible dans %s : %s", channel.id, e)
    return True


async def repair_pending(guild) -> None:
    """Locations débitées dont le salon n'a jamais été créé (bot arrêté entre les deux)."""
    rows = await db_manager.fetch(
        "SELECT id, user_id, created_at < NOW() - INTERVAL '1 hour' AS stale FROM voice_rentals "
        "WHERE status = 'pending' "
        "AND created_at < NOW() - INTERVAL '2 minutes'")
    for row in rows:
        member, category = guild.get_member(row["user_id"]), await _category(guild)
        # Trop ancienne : le temps payé est entamé, on rend les pièces.
        if row["stale"] or member is None or category is None:
            await db_manager.fetchrow("SELECT voice_refund($1)", row["id"])
        else:
            await _create(guild, member, category, row["id"])


async def renew(guild, user_id: int, weeks: int = 1) -> dict:
    rental = await current(user_id)
    if rental is None:
        return {"status": "not_found"}
    member = guild.get_member(user_id)
    if member is None:
        return {"status": "not_member"}
    if rental["status"] == "active" and await _channel(guild, rental["channel_id"]) is None:
        await channel_deleted(rental["channel_id"])  # supprimé pendant que le bot était arrêté
        return {"status": "not_found"}
    await shop.mark_infinite(member)
    row = await db_manager.fetchrow("SELECT * FROM voice_renew($1, $2, $3)", user_id, rental["id"], weeks)
    expires = row["new_expires_at"]
    return {"status": row["status"], "balance": row["new_balance"],
            "expires_at": expires.isoformat() if expires else None}


async def abandon(user_id: int) -> dict:
    rental_id = await db_manager.fetchval(
        "SELECT id FROM voice_rentals WHERE user_id = $1 AND status = 'active'", user_id)
    if rental_id is None:
        return {"status": "not_found"}
    await db_manager.execute("UPDATE voice_rentals SET abandoned = TRUE WHERE id = $1", rental_id)
    return {"status": "abandoned"}


async def end(guild, rental_id: int, reason: str) -> bool:
    """Supprime le salon puis termine la location. `False` : Discord refuse, on retentera."""
    rental = await get(rental_id)
    if rental is None or rental["status"] == "ended":
        return False
    if rental["status"] == "pending":  # aucun salon livré : on rend les pièces
        await db_manager.fetchrow("SELECT voice_refund($1)", rental_id)
        return True
    # Écrit avant la suppression : l'écoute de suppression de salon ne remplace pas ce motif.
    await db_manager.execute("UPDATE voice_rentals SET end_reason = $2 WHERE id = $1", rental_id, reason)
    try:
        channel = await _channel(guild, rental["channel_id"]) if rental["channel_id"] else None
        if channel is not None:
            await channel.delete(reason=f"Location terminée ({reason})")
    except discord.NotFound:
        pass
    except discord.HTTPException as e:
        logger.warning("Salon loué %s impossible à supprimer : %s", rental["channel_id"], e)
        return False
    await db_manager.execute(
        "UPDATE voice_rentals SET status = 'ended', ended_at = NOW() WHERE id = $1 AND status <> 'ended'",
        rental_id)
    return True


async def channel_deleted(channel_id: int) -> None:
    await db_manager.execute(
        "UPDATE voice_rentals SET status = 'ended', ended_at = NOW(), "
        "end_reason = COALESCE(end_reason, 'deleted') WHERE channel_id = $1 AND status <> 'ended'", channel_id)


async def remind(guild, now: datetime | None = None) -> None:
    """Un seul rappel par passage : le plus proche de l'échéance ; les précédents sont soldés avec."""
    now = now or datetime.now(timezone.utc)
    rows = await db_manager.fetch(
        "SELECT * FROM voice_rentals WHERE status = 'active' AND NOT abandoned "
        "AND expires_at > NOW() AND expires_at <= NOW() + INTERVAL '48 hours'")
    for row in rows:
        left = (row["expires_at"] - now).total_seconds() / 3600
        stage = next((h for h in REMINDERS if left <= h), None)
        member = guild.get_member(row["user_id"])
        if row["abandoned"] or stage is None or row[f"reminded_{stage}"] or member is None:
            continue
        marks = ", ".join(f"reminded_{h} = TRUE" for h in REMINDERS if h >= stage)
        await db_manager.execute(f"UPDATE voice_rentals SET {marks} WHERE id = $1", row["id"])
        try:
            await _notify(member, row, stage)
        except Exception as e:
            logger.warning("Rappel de salon impossible pour %s : %s", member.id, e)


async def _notify(member, rental, hours: int) -> None:
    title = f"Ton salon vocal expire dans moins de {hours} h"
    await voice_manager.sync_member(
        member.id, member.name, member.display_name,
        member.display_avatar.key if member.display_avatar else None)
    await db_manager.execute(
        "INSERT INTO user_notifications (user_id, type, title, description, related_id) "
        "VALUES ($1, 'voice_room', $2, $3, $4)",
        member.id, title, "Renouvelle-le depuis la boutique pour le garder.", rental["id"])
    when = int(rental["expires_at"].timestamp())
    try:
        await member.send(f"⏳ {title} (<t:{when}:R>).", view=dm_view(rental["id"]))
    except discord.HTTPException:
        logger.info("MP fermés pour %s : rappel sur le site seulement", member.id)


async def restore_access(guild, user_id: int | None = None) -> None:
    """Accorde l'accès des locataires à leur mute : retiré s'il manque encore, rendu une fois levé.

    Seul le rôle compte, comme pour le retrait : à la levée, le cas est encore ouvert."""
    rows = await db_manager.fetch("SELECT user_id, channel_id FROM voice_rentals WHERE status = 'active'")
    role_id = await mute_role_id(guild.id)
    for row in rows:
        if user_id is not None and row["user_id"] != user_id:
            continue
        member, channel = guild.get_member(row["user_id"]), guild.get_channel(row["channel_id"])
        if member is None or channel is None:
            continue
        try:
            if any(r.id == role_id for r in member.roles):
                await perms.revoke_allows(channel, member, keep_view=True)
            else:
                await perms.restore_renter(channel, member)
        except discord.HTTPException as e:
            logger.warning("Accès du locataire non réglé sur %s : %s", channel.id, e)


async def expire(guild) -> None:
    """Salons échus, et ceux dont le locataire est parti pendant que le bot était arrêté."""
    rows = await db_manager.fetch(
        "SELECT id, user_id, channel_id, expires_at <= NOW() AS due FROM voice_rentals WHERE status = 'active'")
    for row in rows:
        try:
            if await _channel(guild, row["channel_id"]) is None:
                await channel_deleted(row["channel_id"])
                continue
        except discord.HTTPException as e:
            logger.warning("Salon loué %s illisible, nouvel essai plus tard : %s", row["channel_id"], e)
            continue
        gone = guild.get_member(row["user_id"]) is None
        if row["due"] or gone:
            await end(guild, row["id"], "left" if gone else "expired")
