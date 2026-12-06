"""Suggestions des membres : proposition, votes (boutons persistants ``sugg:``), décision du staff.

La base porte l'état (``suggestions``, ``suggestion_votes``). Un membre propose 3 suggestions par 24 h ; le texte
passe le même filtre que les publicités (aucun lien, aucun mot bloqué). Le staff tranche : un statut final
(approuvée, refusée, réalisée) ferme les votes.
"""
from __future__ import annotations

import logging

import discord

from utils import ads, settings
from utils.automod_actions import is_staff
from utils.database import db_manager
from utils.embed_style import Colors

logger = logging.getLogger(__name__)

DAILY_LIMIT = 3
MIN_LEN, MAX_LEN = 10, 1000
NONE = discord.AllowedMentions.none()
STATUSES = {
    "open": ("🗳️ Ouverte", Colors.BLUE),
    "considered": ("🔎 À l'étude", Colors.ORANGE),
    "approved": ("✅ Approuvée", Colors.GREEN),
    "rejected": ("❌ Refusée", Colors.RED),
    "done": ("🎉 Réalisée", Colors.GREEN),
}
TextChannelType = discord.TextChannel
VOTING = ("open", "considered")


# ── Base ─────────────────────────────────────────────────────────────────────

async def recent_count(user_id: int) -> int:
    return await db_manager.fetchval(
        "SELECT count(*) FROM suggestions WHERE user_id = $1 AND created_at > now() - INTERVAL '24 hours'", user_id)


async def insert(guild_id: int, user_id: int, content: str) -> int:
    return await db_manager.fetchval(
        "INSERT INTO suggestions (guild_id, user_id, content) VALUES ($1, $2, $3) RETURNING id",
        guild_id, user_id, content)


async def get(suggestion_id: int):
    return await db_manager.fetchrow("SELECT * FROM suggestions WHERE id = $1", suggestion_id)


async def set_message(suggestion_id: int, channel_id: int, message_id: int) -> None:
    await db_manager.execute("UPDATE suggestions SET channel_id = $2, message_id = $3 WHERE id = $1",
                             suggestion_id, channel_id, message_id)


async def delete(suggestion_id: int) -> None:
    await db_manager.execute("DELETE FROM suggestions WHERE id = $1", suggestion_id)


async def counts(suggestion_id: int) -> tuple[int, int]:
    row = await db_manager.fetchrow(
        "SELECT count(*) FILTER (WHERE vote = 1) AS up, count(*) FILTER (WHERE vote = -1) AS down "
        "FROM suggestion_votes WHERE suggestion_id = $1", suggestion_id)
    return row["up"], row["down"]


async def cast(suggestion_id: int, user_id: int, vote: int) -> str:
    """Poser un vote ; le même vote une seconde fois le retire. ``added`` | ``changed`` | ``removed``."""
    previous = await db_manager.fetchval(
        "SELECT vote FROM suggestion_votes WHERE suggestion_id = $1 AND user_id = $2", suggestion_id, user_id)
    if previous == vote:
        await db_manager.execute("DELETE FROM suggestion_votes WHERE suggestion_id = $1 AND user_id = $2",
                                 suggestion_id, user_id)
        return "removed"
    await db_manager.execute(
        "INSERT INTO suggestion_votes (suggestion_id, user_id, vote) VALUES ($1, $2, $3) "
        "ON CONFLICT (suggestion_id, user_id) DO UPDATE SET vote = EXCLUDED.vote", suggestion_id, user_id, vote)
    return "added" if previous is None else "changed"


async def decide(suggestion_id: int, status: str, staff_id: int, note: str | None) -> bool:
    return await db_manager.fetchval(
        "UPDATE suggestions SET status = $2, decided_by = $3, decided_at = now(), staff_note = $4 "
        "WHERE id = $1 RETURNING TRUE", suggestion_id, status, staff_id, note) is True


# ── Affichage ────────────────────────────────────────────────────────────────

def render(row, up: int, down: int, author_name: str) -> discord.Embed:
    label, color = STATUSES[row["status"]]
    embed = discord.Embed(title=f"💡 Suggestion n° {row['id']}", description=row["content"], color=color)
    embed.add_field(name="Statut", value=label)
    embed.add_field(name="Votes", value=f"👍 {up} · 👎 {down}")
    if row["staff_note"]:
        embed.add_field(name="Réponse du staff", value=row["staff_note"][:1000], inline=False)
    embed.set_footer(text=f"Proposée par {author_name}")
    return embed


def view_for(row) -> discord.ui.View | None:
    if row["status"] not in VOTING:
        return None
    from utils.suggestions_views import VoteButton
    view = discord.ui.View(timeout=None)
    view.add_item(VoteButton(row["id"], 1))
    view.add_item(VoteButton(row["id"], -1))
    return view


async def refresh(guild, suggestion_id: int) -> None:
    """Remet à jour l'embed (votes, statut). Un message disparu ou illisible est ignoré."""
    row = await get(suggestion_id)
    if row is None or not row["message_id"]:
        return
    channel = guild.get_channel(row["channel_id"])
    if channel is None:
        return
    up, down = await counts(suggestion_id)
    member = guild.get_member(row["user_id"])
    try:
        await channel.get_partial_message(row["message_id"]).edit(
            embed=render(row, up, down, member.display_name if member else "un membre"),
            view=view_for(row), allowed_mentions=NONE)
    except discord.HTTPException as e:
        logger.warning("Suggestion %s : message non mis à jour : %s", suggestion_id, e)


# ── Actions ──────────────────────────────────────────────────────────────────

async def propose(guild, member, text: str) -> dict:
    text = text.strip()
    if not MIN_LEN <= len(text) <= MAX_LEN:
        return {"status": "invalid", "error": f"La suggestion doit faire de {MIN_LEN} à {MAX_LEN} caractères."}
    channel = guild.get_channel(settings.get_int("suggestion_channel") or 0)
    if not isinstance(channel, TextChannelType):
        return {"status": "not_configured", "error": "Le salon des suggestions n'est pas réglé."}
    from utils.voice_rooms import is_muted
    if await is_muted(member):
        return {"status": "forbidden", "error": "Tu ne peux pas proposer de suggestion en ce moment."}
    if ads.has_link(text) or await ads.has_blocked_word(guild.id, text):
        return {"status": "invalid", "error": "Ni lien ni mot bloqué dans une suggestion."}
    if await recent_count(member.id) >= DAILY_LIMIT:
        return {"status": "quota", "error": f"Tu as déjà proposé {DAILY_LIMIT} suggestions ces dernières 24 h."}
    suggestion_id = await insert(guild.id, member.id, text)
    row = await get(suggestion_id)
    try:
        message = await channel.send(embed=render(row, 0, 0, member.display_name), view=view_for(row),
                                     allowed_mentions=NONE)
    except discord.HTTPException as e:
        logger.warning("Suggestion %s non publiée : %s", suggestion_id, e)
        await delete(suggestion_id)
        return {"status": "failed", "error": "Discord a refusé la publication : réessaie plus tard."}
    await set_message(suggestion_id, channel.id, message.id)
    return {"status": "ok", "id": suggestion_id}


async def vote(guild, user, suggestion_id: int, value: int) -> str:
    row = await get(suggestion_id)
    if row is None:
        return "Suggestion introuvable."
    if row["status"] not in VOTING:
        return "Les votes sont clos pour cette suggestion."
    if row["user_id"] == user.id:
        return "Tu ne peux pas voter pour ta propre suggestion."
    result = await cast(suggestion_id, user.id, value)
    await refresh(guild, suggestion_id)
    return {"added": "Vote enregistré.", "changed": "Vote modifié.", "removed": "Vote retiré."}[result]


async def set_status(guild, staff, suggestion_id: int, status: str, note: str | None) -> str:
    if status not in STATUSES or status == "open":
        return "Statut inconnu."
    if not is_staff(staff):
        return "Réservé au staff."
    if not await decide(suggestion_id, status, staff.id, (note or "").strip()[:1000] or None):
        return "Suggestion introuvable."
    await refresh(guild, suggestion_id)
    row = await get(suggestion_id)
    author = guild.get_member(row["user_id"])
    if author is not None and not author.bot:
        try:
            await author.send(f"💡 Ta suggestion n° {suggestion_id} est passée en « {STATUSES[status][0]} ».",
                              allowed_mentions=NONE)
        except discord.HTTPException:
            pass  # MP fermés : le statut reste visible dans le salon
    return f"Suggestion n° {suggestion_id} : {STATUSES[status][0]}."
