"""Sondages : ``/sondage``, votes par boutons persistants (``poll:<id>:<option>``), clôture automatique.

Un vote par membre (choix unique) ou plusieurs (choix multiple, un clic bascule). Les votes sont anonymes pour les
membres : seuls les totaux s'affichent. Un membre a 2 sondages ouverts au plus ; le staff n'est pas limité.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import discord

from utils import ads
from utils.automod_actions import is_staff
from utils.database import db_manager
from utils.embed_style import Colors, progress_bar

logger = logging.getLogger(__name__)

MEMBER_OPEN_MAX = 2
MIN_OPTIONS, MAX_OPTIONS = 2, 5
NONE = discord.AllowedMentions.none()
DURATIONS = {"1 heure": 60, "6 heures": 360, "1 jour": 1440, "3 jours": 4320, "7 jours": 10080}


# ── Règles pures ─────────────────────────────────────────────────────────────

def parse_options(raw: str) -> list[str] | None:
    """Options séparées par « | » : 2 à 5, 1 à 80 caractères, sans doublon ; ``None`` sinon."""
    options = [" ".join(part.split()) for part in raw.split("|")]
    options = [o for o in options if o]
    if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        return None
    if any(len(o) > 80 for o in options) or len({o.casefold() for o in options}) != len(options):
        return None
    return options


def tally(options: list[str], votes: list) -> list[int]:
    totals = [0] * len(options)
    for vote in votes:
        if 0 <= vote["option_idx"] < len(totals):
            totals[vote["option_idx"]] += 1
    return totals


def render(row, totals: list[int], voters: int, closed: bool) -> discord.Embed:
    options = row["options"] if isinstance(row["options"], list) else json.loads(row["options"])
    total = sum(totals)
    lines = []
    for index, (option, count) in enumerate(zip(options, totals)):
        lines.append(f"**{index + 1}. {option}**\n{progress_bar(count, total or 1, length=12)} · {count}")
    embed = discord.Embed(title=f"📊 {row['question']}", description="\n\n".join(lines),
                          color=Colors.GREY if closed else Colors.BLUE)
    ends = int(row["ends_at"].timestamp())
    embed.add_field(name="Statut", value="🔒 Clos" if closed else f"Se termine <t:{ends}:R>")
    embed.add_field(name="Votants", value=str(voters))
    embed.set_footer(text=("Plusieurs choix possibles" if row["multiple"] else "Un seul choix") + f" · Sondage n° {row['id']}")
    return embed


# ── Base ─────────────────────────────────────────────────────────────────────

async def open_count(user_id: int) -> int:
    return await db_manager.fetchval("SELECT count(*) FROM polls WHERE creator_id = $1 AND NOT closed", user_id)


async def insert(guild_id, creator_id, question, options, multiple, ends_at) -> int:
    return await db_manager.fetchval(
        "INSERT INTO polls (guild_id, creator_id, question, options, multiple, ends_at) "
        "VALUES ($1, $2, $3, $4::jsonb, $5, $6) RETURNING id",
        guild_id, creator_id, question, json.dumps(options, ensure_ascii=False), multiple, ends_at)


async def get(poll_id: int):
    row = await db_manager.fetchrow("SELECT * FROM polls WHERE id = $1", poll_id)
    if row and isinstance(row.get("options"), str):
        row = {**row, "options": json.loads(row["options"])}
    return row


async def set_message(poll_id, channel_id, message_id) -> None:
    await db_manager.execute("UPDATE polls SET channel_id = $2, message_id = $3 WHERE id = $1",
                             poll_id, channel_id, message_id)


async def delete(poll_id: int) -> None:
    await db_manager.execute("DELETE FROM polls WHERE id = $1", poll_id)


async def votes(poll_id: int) -> list:
    return await db_manager.fetch("SELECT user_id, option_idx FROM poll_votes WHERE poll_id = $1", poll_id)


async def own_votes(poll_id: int, user_id: int) -> set[int]:
    rows = await db_manager.fetch("SELECT option_idx FROM poll_votes WHERE poll_id = $1 AND user_id = $2",
                                  poll_id, user_id)
    return {r["option_idx"] for r in rows}


async def add_vote(poll_id, user_id, index) -> None:
    await db_manager.execute(
        "INSERT INTO poll_votes (poll_id, user_id, option_idx) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
        poll_id, user_id, index)


async def remove_votes(poll_id, user_id, index=None) -> None:
    if index is None:
        await db_manager.execute("DELETE FROM poll_votes WHERE poll_id = $1 AND user_id = $2", poll_id, user_id)
    else:
        await db_manager.execute("DELETE FROM poll_votes WHERE poll_id = $1 AND user_id = $2 AND option_idx = $3",
                                 poll_id, user_id, index)


async def claim_close(poll_id: int) -> bool:
    return await db_manager.fetchval(
        "UPDATE polls SET closed = TRUE WHERE id = $1 AND NOT closed RETURNING TRUE", poll_id) is True


async def due(now: datetime) -> list[int]:
    return [r["id"] for r in await db_manager.fetch(
        "SELECT id FROM polls WHERE NOT closed AND ends_at <= $1 ORDER BY ends_at", now)]


# ── Actions ──────────────────────────────────────────────────────────────────

def view_for(poll_id: int, options: list[str]) -> discord.ui.View:
    from utils.polls_views import OptionButton
    view = discord.ui.View(timeout=None)
    for index, option in enumerate(options):
        view.add_item(OptionButton(poll_id, index, option))
    return view


async def refresh(guild, poll_id: int, closed: bool | None = None) -> None:
    row = await get(poll_id)
    if row is None or not row["message_id"]:
        return
    channel = guild.get_channel_or_thread(row["channel_id"])
    if channel is None:
        return
    closed = row["closed"] if closed is None else closed
    cast = await votes(poll_id)
    embed = render(row, tally(row["options"], cast), len({v["user_id"] for v in cast}), closed)
    try:
        await channel.get_partial_message(row["message_id"]).edit(
            embed=embed, view=None if closed else view_for(poll_id, row["options"]), allowed_mentions=NONE)
    except discord.HTTPException as e:
        logger.warning("Sondage %s : message non mis à jour : %s", poll_id, e)


async def create(guild, channel, member, question: str, raw_options: str, minutes: int, multiple: bool,
                 now: datetime | None = None) -> dict:
    question = " ".join(question.split())
    options = parse_options(raw_options)
    if not 5 <= len(question) <= 200:
        return {"status": "invalid", "error": "La question doit faire de 5 à 200 caractères."}
    if options is None:
        return {"status": "invalid", "error": "Donne de 2 à 5 options différentes séparées par « | » (80 caractères au plus)."}
    if minutes not in DURATIONS.values():
        return {"status": "invalid", "error": "Durée inconnue."}
    text = " ".join([question, *options])
    if ads.has_link(text) or await ads.has_blocked_word(guild.id, text):
        return {"status": "invalid", "error": "Ni lien ni mot bloqué dans un sondage."}
    from utils.voice_rooms import is_muted
    if await is_muted(member):
        return {"status": "forbidden", "error": "Tu ne peux pas créer de sondage en ce moment."}
    if not is_staff(member) and await open_count(member.id) >= MEMBER_OPEN_MAX:
        return {"status": "quota", "error": f"Tu as déjà {MEMBER_OPEN_MAX} sondages ouverts : attends qu'ils se terminent."}
    ends_at = (now or datetime.now(timezone.utc)) + timedelta(minutes=minutes)
    poll_id = await insert(guild.id, member.id, question, options, multiple, ends_at)
    row = await get(poll_id)
    try:
        message = await channel.send(embed=render(row, [0] * len(options), 0, False),
                                     view=view_for(poll_id, options), allowed_mentions=NONE)
    except discord.HTTPException as e:
        logger.warning("Sondage %s non publié : %s", poll_id, e)
        await delete(poll_id)
        return {"status": "failed", "error": "Discord a refusé la publication dans ce salon."}
    await set_message(poll_id, channel.id, message.id)
    return {"status": "ok", "id": poll_id}


async def vote(guild, user, poll_id: int, index: int, now: datetime | None = None) -> str:
    row = await get(poll_id)
    if row is None:
        return "Sondage introuvable."
    if row["closed"] or row["ends_at"] <= (now or datetime.now(timezone.utc)):
        return "Ce sondage est clos."
    if not 0 <= index < len(row["options"]):
        return "Option inconnue."
    mine = await own_votes(poll_id, user.id)
    if index in mine:
        await remove_votes(poll_id, user.id, index)
        message = "Vote retiré."
    else:
        if not row["multiple"]:
            await remove_votes(poll_id, user.id)
        await add_vote(poll_id, user.id, index)
        message = f"Vote enregistré : {row['options'][index]}."
    await refresh(guild, poll_id)
    return message


async def close(guild, poll_id: int) -> bool:
    """Clôture (une seule fois) : le message perd ses boutons et affiche le résultat."""
    if not await claim_close(poll_id):
        return False
    await refresh(guild, poll_id, closed=True)
    return True


async def close_due(guild, now: datetime | None = None) -> None:
    for poll_id in await due(now or datetime.now(timezone.utc)):
        try:
            await close(guild, poll_id)
        except Exception as e:
            logger.error("Clôture du sondage %s : %s", poll_id, e, exc_info=True)


async def cancel_by(guild, user, poll_id: int) -> str:
    row = await get(poll_id)
    if row is None:
        return "Sondage introuvable."
    if row["creator_id"] != user.id and not is_staff(user):
        return "Seul le créateur du sondage ou le staff peut le clore."
    if not await close(guild, poll_id):
        return "Ce sondage est déjà clos."
    return f"Sondage n° {poll_id} clos."
