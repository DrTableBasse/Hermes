"""Tombolas et paris joués depuis le site. La visibilité suit le salon de l'annonce : un événement
lancé dans un salon réservé n'apparaît pas, et ne se joue pas, pour qui ne voit pas ce salon."""
import time

import discord

from utils.economy import events
from utils.core.database import db_manager


def _player(guild, user_id: int):
    """Le membre, s'il pourrait cliquer sur Discord (ni exclu temporairement, ni règlement à valider)."""
    member = guild.get_member(user_id)
    if member is None or member.pending or member.is_timed_out():
        return None
    return member


async def _visible(guild, member, event) -> bool:
    if not event["message_id"]:
        return False
    channel = guild.get_channel_or_thread(event["channel_id"])
    if channel is None:  # fil archivé : absent du cache
        try:
            channel = await guild.fetch_channel(event["channel_id"])
        except discord.HTTPException:
            return False
    # Les droits d'un fil privé ne se lisent pas sur son salon parent : il reste réservé à Discord.
    if channel.type == discord.ChannelType.private_thread:
        return False
    rights = channel.permissions_for(member)
    if channel.type in (discord.ChannelType.voice, discord.ChannelType.stage_voice) and not rights.connect:
        return False
    return rights.view_channel and rights.read_message_history and await _announced(channel, event["message_id"])


_SEEN: dict[int, float] = {}  # annonce vue : jusqu'à quand ne pas redemander à Discord
SEEN_SECONDS = 60


async def _announced(channel, message_id: int) -> bool:
    """L'annonce existe toujours : supprimée, elle ne se joue plus non plus depuis le site."""
    if _SEEN.get(message_id, 0) > time.monotonic():
        return True
    try:
        await channel.fetch_message(message_id)
    except (discord.NotFound, discord.Forbidden):
        return False
    except discord.HTTPException:  # panne passagère : ne pas fermer l'événement pour ça
        return True
    _SEEN[message_id] = time.monotonic() + SEEN_SECONDS
    return True


def _open(event) -> bool:
    return event is not None and event["status"] == "open" and not event["expired"]


async def listing(guild, user_id: int) -> list[dict]:
    member = _player(guild, user_id)
    if member is None:
        return []
    ids = await db_manager.fetch(
        "SELECT id FROM wafi_events WHERE status = 'open' AND closes_at > NOW() ORDER BY closes_at")
    mine = {r["event_id"]: {"choice": r["choice"], "qty": r["qty"]} for r in await db_manager.fetch(
        "SELECT event_id, choice, qty FROM wafi_stakes WHERE user_id = $1", user_id)}
    result = []
    for row in ids:
        event = await events.get(row["id"])
        if not _open(event) or not await _visible(guild, member, event):
            continue
        totals = await events.totals(event["id"])
        choices = len(event["options"]) if event["kind"] == "bet" else 1
        result.append({
            "id": event["id"], "kind": event["kind"], "title": event["title"], "options": list(event["options"]),
            "prize": event["item_name"], "pot": event["pot"], "ticket_price": event["ticket_price"],
            "max_per_user": event["max_per_user"], "closes_at": event["closes_at"].isoformat(),
            "totals": [totals.get(i, 0) for i in range(choices)], "mine": mine.get(event["id"]),
            "creator": event["kind"] == "bet" and event["created_by"] == user_id,
        })
        if len(result) == 25:
            break
    return result


async def stake(guild, user_id: int, event_id: int, choice: int, qty: int) -> dict:
    """Statuts : ceux de `wafi_stake`, plus not_member."""
    member = _player(guild, user_id)
    if member is None:
        return {"status": "not_member"}
    event = await events.get(event_id)
    if not _open(event) or not await _visible(guild, member, event):
        return {"status": "closed"}  # même réponse : ne pas révéler un événement caché
    return await events.stake(user_id, event_id, choice, qty)
