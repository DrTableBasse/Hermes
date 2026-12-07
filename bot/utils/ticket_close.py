"""Fermeture d'un ticket, commune au bouton Discord et au site : transcription, statut, salon.

Les droits sont vérifiés par l'appelant (le cog pour Discord, web-api pour le site).
"""
import html
import io
import logging
import re
import unicodedata
from datetime import datetime

import discord

from utils import ads, ticket_chat
from utils.database import db_manager
from utils.transcript import message_block

logger = logging.getLogger(__name__)

TICKET_TRANSCRIPT_ID = 777140940053151774

_closing: set[int] = set()  # salons en cours de fermeture : une seule transcription


def slug(text: str, max_len: int = 20) -> str:
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text[:max_len] or "ticket"


async def _html_transcript(channel: discord.TextChannel, ticket_num: int) -> bytes:
    messages_html = ""
    async for msg in channel.history(limit=500, oldest_first=True):
        messages_html += message_block(
            author=str(msg.author),
            display_name=msg.author.display_name,
            is_bot=msg.author.bot,
            timestamp=msg.created_at.strftime("%d/%m/%Y %H:%M:%S"),
            content=msg.content or "",
            embeds=[(e.title, e.description, [(f.name, f.value) for f in e.fields])
                    for e in msg.embeds],
            attachments=[(a.url, a.filename) for a in msg.attachments],
        )
    doc = (
        f'<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8">'
        f'<title>Ticket #{ticket_num:04d}</title>'
        f'<style>*{{box-sizing:border-box;margin:0;padding:0}}'
        f'body{{background:#36393f;color:#dcddde;font-family:Arial,sans-serif;line-height:1.4}}'
        f'.hd{{background:#2f3136;padding:20px;border-bottom:2px solid #202225}}'
        f'.hd h1{{color:#fff}}.hd p{{color:#8e9297;font-size:.85em;margin-top:4px}}'
        f'.mg{{display:flex;align-items:flex-start;padding:8px 16px}}.mg:hover{{background:#32353b}}'
        f'.av{{width:40px;height:40px;border-radius:50%;background:#5865f2;margin-right:14px;'
        f'flex-shrink:0;display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700}}'
        f'.mc{{flex:1;min-width:0}}.mh{{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}}'
        f'.un{{font-weight:700;color:#fff}}.bt{{background:#5865f2;color:#fff;font-size:.6em;padding:1px 5px;border-radius:3px}}'
        f'.ts{{color:#72767d;font-size:.72em}}.mt{{margin-top:3px;white-space:pre-wrap;word-break:break-word}}'
        f'.emb{{border-left:4px solid #5865f2;background:#2f3136;border-radius:0 4px 4px 0;'
        f'padding:10px 14px;margin-top:6px;max-width:520px}}'
        f'.att{{margin-top:4px;font-size:.85em}}.att a{{color:#00b0f4}}'
        f'.ft{{background:#2f3136;padding:14px;text-align:center;color:#72767d;font-size:.78em;'
        f'border-top:1px solid #202225}}</style></head>'
        f'<body><div class="hd">'
        f'<h1>🎫 Transcript — Ticket #{ticket_num:04d} ({html.escape(channel.name)})</h1>'
        f'<p>Généré le {datetime.now().strftime("%d/%m/%Y à %H:%M:%S")} • {html.escape(channel.guild.name)}</p></div>'
        f'{messages_html}<div class="ft">Hermes — Système de tickets</div></body></html>'
    )
    return doc.encode("utf-8")


async def close(guild: discord.Guild, channel_id: int, *, closed_by: str, footer: str) -> str:
    """``closed``, ``not_open`` (inconnu, déjà fermé ou en cours) ou ``ad_pending``."""
    if channel_id in _closing:
        return "not_open"
    _closing.add(channel_id)
    try:
        return await _close(guild, channel_id, closed_by, footer)
    finally:
        _closing.discard(channel_id)


async def _close(guild: discord.Guild, channel_id: int, closed_by: str, footer: str) -> str:
    ticket = await db_manager.fetchrow(
        "SELECT id, user_id, subject, ticket_number FROM tickets "
        "WHERE channel_id = $1 AND status = 'open'",
        channel_id,
    )
    if not ticket:
        return "not_open"
    # Fermer sans décision laisserait la publicité payée sans issue.
    if await ads.pending_in(channel_id):
        return "ad_pending"

    channel = guild.get_channel(channel_id)
    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)
        except discord.NotFound:  # supprimé à la main : plus rien à transcrire
            await db_manager.execute(
                "UPDATE tickets SET status = 'closed', closed_at = NOW(), channel_deleted_at = NOW() "
                "WHERE id = $1", ticket["id"])
            ticket_chat.invalidate_cache()
            return "closed"

    transcript_bytes = await _html_transcript(channel, ticket["ticket_number"])
    filename = f"ticket-{ticket['ticket_number']:04d}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.html"

    user = guild.get_member(ticket["user_id"])

    trans_ch = guild.get_channel(TICKET_TRANSCRIPT_ID)
    if trans_ch:
        t_embed = discord.Embed(
            title=f"📄 Transcript — {ticket['subject']}",
            color=discord.Color.blue(),
            timestamp=discord.utils.utcnow(),
        )
        t_embed.add_field(name="Salon", value=channel.name)
        t_embed.add_field(name="Ouvert par", value=user.mention if user else f"`{ticket['user_id']}`")
        t_embed.add_field(name="Fermé par", value=closed_by)
        t_embed.set_footer(text=f"Ticket #{ticket['ticket_number']:04d}")
        await trans_ch.send(
            embed=t_embed,
            file=discord.File(io.BytesIO(transcript_bytes), filename=filename),
        )

    await db_manager.execute(
        "UPDATE tickets SET status = 'closed', closed_at = NOW(), transcript_html = $2 WHERE id = $1",
        ticket["id"], transcript_bytes.decode("utf-8"),
    )
    ticket_chat.invalidate_cache()

    # Renommer le salon : ticket-pseudo✅
    try:
        display = user.display_name if user else str(ticket["user_id"])
        await channel.edit(name=f"ticket-{slug(display)}✅")
    except (discord.Forbidden, discord.HTTPException):
        pass

    close_e = discord.Embed(
        title="🔒 Ticket fermé",
        description=(
            "Ce ticket a été fermé et le transcript a été sauvegardé.\n"
            "**Ce salon sera supprimé automatiquement dans 48h.**"
        ),
        color=discord.Color.red(),
        timestamp=discord.utils.utcnow(),
    )
    close_e.set_footer(text=footer)
    try:
        await channel.send(embed=close_e)
    except discord.HTTPException as exc:  # le ticket est déjà fermé : ne pas annoncer un échec
        logger.warning("Fermeture du salon %s non annoncée : %s", channel_id, exc)
    return "closed"
