"""Accès base de la vérification des nouveaux (table member_checks)."""
from __future__ import annotations

from typing import Optional, Sequence

from utils.core.database import db_manager

_DECISIONS = frozenset({"approved", "kicked", "left"})


async def create_check(guild_id: int, user_id: int, reasons: Sequence[str], message_id: Optional[int]) -> int:
    return await db_manager.fetchval(
        "INSERT INTO member_checks (guild_id, user_id, reasons, message_id) VALUES ($1, $2, $3, $4) RETURNING id",
        guild_id, user_id, list(reasons), message_id,
    )


async def get_check(check_id: int):
    return await db_manager.fetchrow("SELECT * FROM member_checks WHERE id = $1", check_id)


async def get_by_message(message_id: int):
    return await db_manager.fetchrow("SELECT * FROM member_checks WHERE message_id = $1", message_id)


async def was_approved(guild_id: int, user_id: int) -> bool:
    value = await db_manager.fetchval(
        "SELECT 1 FROM member_checks WHERE guild_id = $1 AND user_id = $2 AND status = 'approved' LIMIT 1",
        guild_id, user_id,
    )
    return value is not None


async def decide(check_id: int, status: str, decided_by: str) -> bool:
    """Tranche une vérification encore en attente ; faux si quelqu'un l'a déjà tranchée."""
    if status not in _DECISIONS:
        raise ValueError(f"Décision inconnue : {status}")
    won = await db_manager.fetchval(
        "UPDATE member_checks SET status = $2, decided_by = $3, decided_at = NOW() "
        "WHERE id = $1 AND status = 'pending' RETURNING id",
        check_id, status, decided_by,
    )
    return won is not None


async def reopen(check_id: int) -> None:
    """Remet en attente une décision dont l'exécution a échoué (exclusion refusée)."""
    await db_manager.execute(
        "UPDATE member_checks SET status = 'pending', decided_by = NULL, decided_at = NULL WHERE id = $1",
        check_id,
    )


async def mark_left(guild_id: int, user_id: int) -> None:
    await db_manager.execute(
        "UPDATE member_checks SET status = 'left', decided_at = NOW() "
        "WHERE guild_id = $1 AND user_id = $2 AND status = 'pending'",
        guild_id, user_id,
    )
