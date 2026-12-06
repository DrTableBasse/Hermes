"""Accès base des contestations (table appeals)."""
from __future__ import annotations

from typing import Optional

from utils.core.database import db_manager

_DECISIONS = frozenset({"accepted", "rejected"})
_MAX_REASON = 1000


async def open_appeal(guild_id: int, user_id: int, ticket_channel_id: int, reason: str) -> Optional[int]:
    """Ouvre la contestation ; ``None`` si le membre en a déjà une ouverte (index unique)."""
    return await db_manager.fetchval(
        "INSERT INTO appeals (guild_id, user_id, ticket_channel_id, reason) VALUES ($1, $2, $3, $4) "
        "ON CONFLICT DO NOTHING RETURNING id",
        guild_id, user_id, ticket_channel_id, reason[:_MAX_REASON],
    )


async def get_open(guild_id: int, user_id: int):
    return await db_manager.fetchrow(
        "SELECT * FROM appeals WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
        guild_id, user_id,
    )


async def get_appeal(appeal_id: int):
    return await db_manager.fetchrow("SELECT * FROM appeals WHERE id = $1", appeal_id)


async def reopen(appeal_id: int) -> None:
    """Remet une contestation en cours quand l'exécution de la décision a échoué."""
    await db_manager.execute(
        "UPDATE appeals SET status = 'open', decided_by = NULL, decided_at = NULL WHERE id = $1", appeal_id)


async def get_by_channel(ticket_channel_id: int):
    return await db_manager.fetchrow(
        "SELECT * FROM appeals WHERE ticket_channel_id = $1 ORDER BY id DESC LIMIT 1",
        ticket_channel_id,
    )


async def decide(appeal_id: int, status: str, decided_by: str) -> bool:
    """Tranche une contestation ouverte ; faux si quelqu'un l'a déjà tranchée."""
    if status not in _DECISIONS:
        raise ValueError(f"Décision inconnue : {status}")
    won = await db_manager.fetchval(
        "UPDATE appeals SET status = $2, decided_by = $3, decided_at = NOW() "
        "WHERE id = $1 AND status = 'open' RETURNING id",
        appeal_id, status, decided_by,
    )
    return won is not None
