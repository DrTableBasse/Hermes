"""Journal des messages écrits dans les salons loués."""
from __future__ import annotations

import json

import discord

from utils.core.database import db_manager


async def record(message) -> None:
    if message.author.bot or message.channel.type != discord.ChannelType.voice:
        return
    rental_id = await db_manager.fetchval(
        "SELECT id FROM voice_rentals WHERE channel_id = $1 AND status = 'active'", message.channel.id)
    if rental_id is None:
        return
    files = [{"name": a.filename, "url": a.url} for a in message.attachments]
    await db_manager.execute(
        "INSERT INTO voice_rental_messages (message_id, rental_id, author_id, author_name, original_content, "
        "content, attachments) VALUES ($1, $2, $3, $4, $5, $5, $6::jsonb) ON CONFLICT (message_id) DO NOTHING",
        message.id, rental_id, message.author.id, str(message.author), message.content, json.dumps(files))


async def record_edit(message_id: int, content: str) -> None:
    await db_manager.execute(
        "UPDATE voice_rental_messages SET content = $2, edited_at = NOW() "
        "WHERE message_id = $1 AND content <> $2", message_id, content)


async def record_delete(message_ids) -> None:
    await db_manager.execute(
        "UPDATE voice_rental_messages SET deleted_at = NOW() WHERE message_id = ANY($1::bigint[]) "
        "AND deleted_at IS NULL", list(message_ids))


async def purge() -> None:
    await db_manager.execute(
        "DELETE FROM voice_rental_messages m USING voice_rentals v "
        "WHERE v.id = m.rental_id AND v.ended_at < NOW() - INTERVAL '90 days'")
