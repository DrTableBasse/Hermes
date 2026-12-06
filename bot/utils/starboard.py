"""Starboard : un message qui reçoit assez de ⭐ est repris dans le salon du starboard.

Compte : membres distincts, ni le bot ni l'auteur du message. Un message n'est repris qu'une fois (``starboard_posts``) ;
la reprise suit ensuite le nombre de ⭐ (le compteur peut baisser, la reprise n'est jamais retirée). Seuls les salons
que ``@everyone`` voit (hors NSFW, hors starboard lui-même) sont éligibles : aucun message privé ne ressort.
"""
from __future__ import annotations

import logging

import discord

from utils import settings
from utils.database import db_manager
from utils.embed_style import Colors

logger = logging.getLogger(__name__)

STAR = "⭐"
DEFAULT_THRESHOLD = 4
NONE = discord.AllowedMentions.none()
TextChannelType = discord.TextChannel


def threshold() -> int:
    return max(1, settings.get_int("starboard_threshold", DEFAULT_THRESHOLD) or DEFAULT_THRESHOLD)


def eligible(channel, board_id: int | None) -> bool:
    """Salon public (visible par @everyone), non NSFW, distinct du starboard."""
    if channel is None or channel.id == board_id or getattr(channel, "nsfw", False):
        return False
    parent = getattr(channel, "parent", None)
    base = parent if isinstance(channel, discord.Thread) and parent is not None else channel
    if getattr(base, "nsfw", False) or not hasattr(base, "permissions_for"):
        return False
    return bool(base.permissions_for(base.guild.default_role).view_channel)


# ── Base ─────────────────────────────────────────────────────────────────────

async def get(message_id: int):
    return await db_manager.fetchrow("SELECT * FROM starboard_posts WHERE message_id = $1", message_id)


async def create(message_id, channel_id, author_id, board_message_id, stars) -> bool:
    """Une seule reprise par message : ``False`` si une autre passe l'a déjà posée."""
    return await db_manager.fetchval(
        "INSERT INTO starboard_posts (message_id, channel_id, author_id, board_message_id, stars) "
        "VALUES ($1, $2, $3, $4, $5) ON CONFLICT (message_id) DO NOTHING RETURNING TRUE",
        message_id, channel_id, author_id, board_message_id, stars) is True


async def set_stars(message_id: int, stars: int) -> None:
    await db_manager.execute("UPDATE starboard_posts SET stars = $2 WHERE message_id = $1", message_id, stars)


# ── Affichage ────────────────────────────────────────────────────────────────

def render(message, stars: int) -> discord.Embed:
    embed = discord.Embed(description=message.content[:3500] or None, color=0xFFAC33,
                          timestamp=message.created_at)
    embed.set_author(name=message.author.display_name, icon_url=message.author.display_avatar.url)
    image = next((a for a in message.attachments if (a.content_type or "").startswith("image/")), None)
    if image is not None:
        embed.set_image(url=image.url)
    others = [a.filename for a in message.attachments if a is not image]
    if others:
        embed.add_field(name="Pièces jointes", value=", ".join(others)[:500], inline=False)
    embed.add_field(name="Message d'origine", value=f"[Aller au message]({message.jump_url})", inline=False)
    return embed


def header(message, stars: int) -> str:
    return f"{STAR} **{stars}** · {message.channel.mention}"


async def count_stars(message) -> int:
    for reaction in message.reactions:
        if str(reaction.emoji) == STAR:
            return len([u async for u in reaction.users() if not u.bot and u.id != message.author.id])
    return 0


# ── Passage ──────────────────────────────────────────────────────────────────

async def on_reaction_change(guild, channel_id: int, message_id: int) -> None:
    board = guild.get_channel(settings.get_int("starboard_channel") or 0)
    if not isinstance(board, TextChannelType):
        return
    channel = guild.get_channel_or_thread(channel_id)
    if not eligible(channel, board.id):
        return
    try:
        message = await channel.fetch_message(message_id)
    except discord.HTTPException:
        return
    if message.author.bot:
        return
    stars = await count_stars(message)
    known = await get(message_id)
    if known is None:
        if stars < threshold():
            return
        try:
            posted = await board.send(header(message, stars), embed=render(message, stars), allowed_mentions=NONE)
        except discord.HTTPException as e:
            logger.warning("Starboard : message %s non repris : %s", message_id, e)
            return
        if not await create(message_id, channel_id, message.author.id, posted.id, stars):
            await posted.delete()  # une autre passe a repris ce message entre-temps
        return
    if known["stars"] == stars:
        return
    await set_stars(message_id, stars)
    if known["board_message_id"]:
        try:
            await board.get_partial_message(known["board_message_id"]).edit(content=header(message, stars))
        except discord.HTTPException as e:
            logger.warning("Starboard : compteur du message %s non mis à jour : %s", message_id, e)
