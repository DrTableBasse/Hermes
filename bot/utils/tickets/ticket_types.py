"""Types de tickets du panneau : lecture, validation des réponses, création unique.

Discord (liste déroulante + formulaire) et le site (API interne du bot) passent tous deux par
``create_ticket_from_type`` : une seule règle d'unicité, une seule validation.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

import discord

from utils.core.database import db_manager

logger = logging.getLogger(__name__)

SHORT_MAX = 100
LONG_MAX = 1000
SUBJECT_ANSWER_MAX = 80
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class TicketField:
    label: str
    required: bool
    long: bool
    placeholder: Optional[str]


@dataclass(frozen=True)
class TicketType:
    id: int
    slug: str
    label: str
    emoji: str
    description: str
    prefix: str
    position: int
    enabled: bool
    fields: list[TicketField]


@dataclass
class OpenResult:
    status: str  # opened | already | invalid | unavailable | failed
    channel: Optional[discord.abc.GuildChannel] = None
    errors: list[str] = field(default_factory=list)


def _parse_fields(raw) -> list[TicketField]:
    data = json.loads(raw) if isinstance(raw, (str, bytes)) else (raw or [])
    return [
        TicketField(str(f["label"]), bool(f.get("required", False)), bool(f.get("long", False)),
                    f.get("placeholder"))
        for f in data
    ]


def _to_type(row) -> TicketType:
    return TicketType(
        id=row["id"], slug=row["slug"], label=row["label"], emoji=row["emoji"],
        description=row["description"] or "", prefix=row["prefix"], position=row["position"],
        enabled=row["enabled"], fields=_parse_fields(row["fields"]),
    )


_SELECT = ("SELECT id, slug, label, emoji, description, prefix, position, enabled, fields "
           "FROM ticket_types")


async def load_types(guild_id: int, *, only_enabled: bool = True) -> list[TicketType]:
    where = "WHERE guild_id = $1" + (" AND enabled = TRUE" if only_enabled else "")
    rows = await db_manager.fetch(f"{_SELECT} {where} ORDER BY position, id", guild_id)
    # Un type sans champ (ancien assistant) ne produirait qu'un formulaire vide.
    return [t for t in (_to_type(r) for r in rows) if t.fields]


async def get_type(type_id: int) -> Optional[TicketType]:
    row = await db_manager.fetchrow(f"{_SELECT} WHERE id = $1", type_id)
    return _to_type(row) if row else None


def validate_answers(ticket_type: TicketType,
                     answers: Sequence[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Associe chaque réponse à son libellé ; renvoie ``(paires nettoyées, erreurs)``."""
    if len(answers) != len(ticket_type.fields):
        return [], ["Le formulaire ne correspond plus à ce type de ticket, rouvre le formulaire."]
    clean: list[tuple[str, str]] = []
    errors: list[str] = []
    for spec, raw in zip(ticket_type.fields, answers):
        value = _CONTROL.sub("", raw or "").strip()
        limit = LONG_MAX if spec.long else SHORT_MAX
        if spec.required and not value:
            errors.append(f"« {spec.label} » est obligatoire.")
        elif len(value) > limit:
            errors.append(f"« {spec.label} » est trop long ({limit} caractères au maximum).")
        clean.append((spec.label, value))
    return (clean if not errors else []), errors


async def has_open_panel_ticket(guild_id: int, user_id: int) -> bool:
    """Un ticket de panneau (avec un type) ouvert ; automod et contestations ne comptent pas."""
    found = await db_manager.fetchval(
        "SELECT 1 FROM tickets WHERE guild_id = $1 AND user_id = $2 "
        "AND status = 'open' AND type_id IS NOT NULL LIMIT 1",
        guild_id, user_id,
    )
    return found is not None


_locks: dict[int, asyncio.Lock] = {}


def _lock_for(user_id: int) -> asyncio.Lock:
    return _locks.setdefault(user_id, asyncio.Lock())


async def create_ticket_from_type(bot, guild: discord.Guild, member: discord.Member,
                                  type_id: int, answers: Sequence[str]) -> OpenResult:
    """Seule voie de création d'un ticket de panneau (formulaire Discord et API du site)."""
    ticket_type = await get_type(type_id)
    if ticket_type is None or not ticket_type.enabled:
        return OpenResult("unavailable")
    clean, errors = validate_answers(ticket_type, answers)
    if errors:
        return OpenResult("invalid", errors=errors)
    async with _lock_for(member.id):
        if await has_open_panel_ticket(guild.id, member.id):
            return OpenResult("already")
        tickets = bot.get_cog("Tickets")
        if tickets is None:
            logger.error("Cog Tickets absent : ticket de panneau non créé pour %s", member.id)
            return OpenResult("failed")
        first = next((v for _, v in clean if v), "")
        subject = f"{ticket_type.label} — {first[:SUBJECT_ANSWER_MAX]}" if first else ticket_type.label
        description = "\n".join(f"**{label}** : {value}" for label, value in clean if value)
        created = await tickets.create_ticket_channel(
            guild, member, subject, description,
            prefix=ticket_type.prefix, type_id=ticket_type.id, answers=clean,
        )
        if created is None:
            return OpenResult("failed")
        channel, _number = created
        return OpenResult("opened", channel)
