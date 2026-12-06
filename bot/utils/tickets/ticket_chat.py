"""Discussion d'un ticket depuis le site.

Le salon Discord reste la source de vérité : le bot relit son historique et y poste les messages
écrits sur le site (embed « pseudo + avatar », sans aucune mention possible).
"""
from __future__ import annotations

import io
import logging
import re
import time
from typing import Optional

import discord

from utils.core.database import db_manager, notification_manager

logger = logging.getLogger(__name__)

SITE_FOOTER = "via le site"
CONTENT_MAX = 1000
PAGE_SIZE = 50
IMAGE_MAX = 5 * 1024 * 1024
PNG_MAGIC = bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A])
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _attachments(msg) -> list[dict]:
    return [
        {"url": a.url, "filename": a.filename, "image": (a.content_type or "").startswith("image/")}
        for a in msg.attachments
    ]


def _embed_image(emb) -> list[dict]:
    """Image d'un message du site : Discord la retire des pièces jointes quand l'embed l'utilise."""
    url = (emb.image.url if emb.image else None) or ""
    if not url.startswith("https://"):
        return []
    return [{"url": url, "filename": url.split("?")[0].rsplit("/", 1)[-1], "image": True}]


def serialize_message(msg) -> Optional[dict]:
    """Message rendu par le site, ou ``None`` (embeds et boutons du bot, message vide)."""
    base = {"id": str(msg.id), "created_at": msg.created_at.isoformat()}
    if msg.author.bot:
        for emb in msg.embeds:
            footer = emb.footer.text if emb.footer else None
            if footer and footer.startswith(SITE_FOOTER):
                uid = footer.split("·")[-1].strip() if "·" in footer else ""
                return {**base, "author_id": uid, "author_name": emb.author.name or "Membre",
                        "avatar_url": emb.author.icon_url or None, "content": emb.description or "",
                        "from_site": True, "attachments": _attachments(msg) or _embed_image(emb)}
        return None
    content = (msg.clean_content or "").strip()
    attachments = _attachments(msg)
    if not content and not attachments:
        return None
    return {**base, "author_id": str(msg.author.id), "author_name": msg.author.display_name,
            "avatar_url": msg.author.display_avatar.url, "content": content,
            "from_site": False, "attachments": attachments}


def sniff_image(data: bytes) -> Optional[str]:
    """Extension d'une image PNG, JPEG, GIF ou WebP reconnue à ses premiers octets, sinon ``None``."""
    if data.startswith(PNG_MAGIC):
        return "png"
    if data.startswith(bytes([0xFF, 0xD8, 0xFF])):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


async def _ticket(channel_id: int):
    return await db_manager.fetchrow("SELECT status FROM tickets WHERE channel_id = $1", channel_id)


async def fetch_messages(guild: discord.Guild, channel_id: int, after: Optional[int]) -> Optional[dict]:
    """Historique du salon d'un ticket (50 messages au plus, du plus ancien au plus récent)."""
    ticket = await _ticket(channel_id)
    channel = guild.get_channel(channel_id)
    if ticket is None or channel is None:
        return None
    after_obj = discord.Object(id=after) if after else None
    out = []
    async for msg in channel.history(limit=PAGE_SIZE, after=after_obj, oldest_first=True):
        item = serialize_message(msg)
        if item is not None:
            out.append(item)
    return {"status": ticket["status"], "messages": out}


async def post_site_message(guild: discord.Guild, channel_id: int, author_id: int, name: str,
                            avatar_url: Optional[str], content: str, image: Optional[bytes] = None) -> dict:
    """Poste le message (texte et/ou image) d'un membre du site dans le salon de son ticket."""
    text = _CONTROL.sub("", content or "").strip()
    ext = sniff_image(image) if image else None
    if len(text) > CONTENT_MAX or (not text and image is None) or (image is not None and (ext is None or len(image) > IMAGE_MAX)):
        return {"status": "invalid", "id": None}
    ticket = await _ticket(channel_id)
    channel = guild.get_channel(channel_id)
    if ticket is None or channel is None:
        return {"status": "unknown", "id": None}
    if ticket["status"] != "open":
        return {"status": "closed", "id": None}
    embed = discord.Embed(description=text or None, color=discord.Color.blurple())
    embed.set_author(name=name[:80] or "Membre", icon_url=avatar_url or None)
    embed.set_footer(text=f"{SITE_FOOTER} · {author_id}")
    kwargs = {}
    if image is not None:
        embed.set_image(url=f"attachment://image.{ext}")
        kwargs["file"] = discord.File(io.BytesIO(image), filename=f"image.{ext}")
    sent = await channel.send(
        embed=embed,
        allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=False),
        **kwargs,
    )
    return {"status": "sent", "id": str(sent.id)}


# ── Activité : qui a parlé en dernier, notification du membre ─────────────────

CACHE_TTL = 30.0
PREVIEW_MAX = 100
_open_cache: tuple[float, dict[int, dict]] = (0.0, {})


def invalidate_cache() -> None:
    """À appeler à l'ouverture et à la fermeture d'un ticket."""
    global _open_cache
    _open_cache = (0.0, {})


async def _open_tickets() -> dict[int, dict]:
    global _open_cache
    at, cached = _open_cache
    if time.monotonic() - at < CACHE_TTL:
        return cached
    rows = await db_manager.fetch(
        "SELECT id, channel_id, user_id, ticket_number FROM tickets WHERE status = 'open'")
    fresh = {r["channel_id"]: dict(r) for r in rows}
    _open_cache = (time.monotonic(), fresh)
    return fresh


async def on_ticket_message(message) -> None:
    """Enregistre l'auteur du dernier message d'un ticket ouvert ; prévient le membre si c'est le staff.

    N'élève jamais d'exception : un incident de base ne doit pas gêner l'écoute des messages.
    """
    try:
        if getattr(message, "guild", None) is None:
            return
        ticket = (await _open_tickets()).get(message.channel.id)
        if ticket is None:
            return
        item = serialize_message(message)
        if item is None:
            return
        is_owner = item["author_id"] == str(ticket["user_id"])
        await db_manager.execute(
            "UPDATE tickets SET last_activity_at = NOW(), last_author_is_owner = $2, "
            "last_staff_message_id = CASE WHEN $2 THEN last_staff_message_id ELSE $3 END WHERE id = $1",
            ticket["id"], is_owner, message.id)
        if is_owner:
            return
        # Une seule notification en attente par ticket : pas de rafale quand le staff écrit plusieurs lignes.
        if await db_manager.fetchval(
                "SELECT 1 FROM user_notifications WHERE user_id = $1 AND type = 'ticket_reply' "
                "AND related_id = $2 AND read = FALSE LIMIT 1", ticket["user_id"], ticket["id"]):
            return
        preview = (item["content"] or "Pièce jointe")[:PREVIEW_MAX]
        await notification_manager.create(
            ticket["user_id"], "ticket_reply", f"Réponse sur ton ticket #{ticket['ticket_number']:04d}",
            preview, ticket["id"])
    except Exception:
        logger.warning("Activité du ticket non enregistrée", exc_info=True)
