"""Accès base de l'automod : config, journal des infractions, strikes et cas."""
from __future__ import annotations

from dataclasses import fields
from typing import Any, Optional, Sequence

from utils.moderation.automod_rules import AutomodConfig
from utils.core.database import db_manager

_CONFIG_COLUMNS = frozenset(f.name for f in fields(AutomodConfig))
_DECISIONS = frozenset({"lifted", "kicked", "closed"})


async def load_config(guild_id: int) -> AutomodConfig:
    row = await db_manager.fetchrow("SELECT * FROM automod_config WHERE guild_id = $1", guild_id)
    return AutomodConfig.from_row(row)


async def save_config(guild_id: int, **changes: Any) -> None:
    """Upsert ; seules les colonnes d'``AutomodConfig`` sont acceptées (noms jamais issus de l'extérieur)."""
    unknown = set(changes) - _CONFIG_COLUMNS
    if unknown:
        raise ValueError(f"Colonnes inconnues : {', '.join(sorted(unknown))}")
    if not changes:
        return
    names = list(changes)
    values = [list(v) if isinstance(v, tuple) else v for v in changes.values()]
    placeholders = ", ".join(f"${i + 2}" for i in range(len(names)))
    updates = ", ".join(f"{n} = EXCLUDED.{n}" for n in names)
    await db_manager.execute(
        f"INSERT INTO automod_config (guild_id, {', '.join(names)}) VALUES ($1, {placeholders}) "
        f"ON CONFLICT (guild_id) DO UPDATE SET {updates}, updated_at = NOW()",
        guild_id, *values,
    )


_ARRAY_TYPES = {
    "blocked_words": "text", "invite_whitelist": "text",
    "exempt_channel_ids": "bigint", "exempt_role_ids": "bigint", "audit_excluded_category_ids": "bigint",
}


def _array_type(column: str) -> str:
    if column not in _ARRAY_TYPES:
        raise ValueError(f"Colonne de liste inconnue : {column}")
    return _ARRAY_TYPES[column]


async def array_add(guild_id: int, column: str, value: Any) -> None:
    """Ajoute une valeur à une liste en une seule instruction (pas de lecture puis écriture)."""
    t = _array_type(column)
    await db_manager.execute(
        f"INSERT INTO automod_config (guild_id, {column}) VALUES ($1, ARRAY[$2::{t}]) "
        f"ON CONFLICT (guild_id) DO UPDATE SET {column} = CASE "
        f"WHEN $2::{t} = ANY(COALESCE(automod_config.{column}, '{{}}')) THEN automod_config.{column} "
        f"ELSE array_append(COALESCE(automod_config.{column}, '{{}}'), $2::{t}) END, updated_at = NOW()",
        guild_id, value,
    )


async def array_remove(guild_id: int, column: str, value: Any) -> None:
    t = _array_type(column)
    await db_manager.execute(
        f"UPDATE automod_config SET {column} = array_remove({column}, $2::{t}), updated_at = NOW() "
        f"WHERE guild_id = $1",
        guild_id, value,
    )


async def log_infraction(guild_id: int, user_id: int, rule: str, reason: str,
                         channel_id: Optional[int]) -> None:
    await db_manager.execute(
        "INSERT INTO automod_logs (guild_id, user_id, action, reason, channel_id) "
        "VALUES ($1, $2, $3, $4, $5)",
        guild_id, user_id, "delete", f"{rule}: {reason}", channel_id,
    )


async def count_strikes(guild_id: int, user_id: int, window_days: int) -> int:
    """Infractions de la fenêtre glissante, depuis la dernière décision du staff sur ce membre."""
    value = await db_manager.fetchval(
        """
        SELECT COUNT(*) FROM automod_logs l
        WHERE l.guild_id = $1 AND l.user_id = $2 AND l.action = 'delete'
          AND l.created_at > GREATEST(
                NOW() - make_interval(days => $3),
                COALESCE((SELECT MAX(c.decided_at) FROM automod_cases c
                          WHERE c.guild_id = $1 AND c.user_id = $2), '-infinity'::timestamptz),
                COALESCE((SELECT MAX(a.decided_at) FROM appeals a
                          WHERE a.guild_id = $1 AND a.user_id = $2 AND a.status = 'accepted'),
                         '-infinity'::timestamptz))
        """,
        guild_id, user_id, window_days,
    )
    return int(value or 0)


async def recent_infractions(guild_id: int, user_id: int, window_days: int, limit: int = 25):
    return await db_manager.fetch(
        "SELECT reason, channel_id, created_at FROM automod_logs "
        "WHERE guild_id = $1 AND user_id = $2 AND action = 'delete' "
        "AND created_at > NOW() - make_interval(days => $3) "
        "ORDER BY created_at DESC LIMIT $4",
        guild_id, user_id, window_days, limit,
    )


async def open_case(guild_id: int, user_id: int, ticket_channel_id: int,
                    locked_channel_ids: Sequence[int] = ()) -> int:
    return await db_manager.fetchval(
        "INSERT INTO automod_cases (guild_id, user_id, ticket_channel_id, locked_channel_ids) "
        "VALUES ($1, $2, $3, $4) RETURNING id",
        guild_id, user_id, ticket_channel_id, list(locked_channel_ids),
    )


async def get_open_case(guild_id: int, user_id: int):
    return await db_manager.fetchrow(
        "SELECT * FROM automod_cases WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
        guild_id, user_id,
    )


async def get_case(case_id: int):
    return await db_manager.fetchrow("SELECT * FROM automod_cases WHERE id = $1", case_id)


async def get_case_by_channel(ticket_channel_id: int):
    return await db_manager.fetchrow(
        "SELECT * FROM automod_cases WHERE ticket_channel_id = $1 ORDER BY id DESC LIMIT 1",
        ticket_channel_id,
    )


async def list_cases(guild_id: int, only_open: bool = True, limit: int = 50):
    return await db_manager.fetch(
        "SELECT * FROM automod_cases WHERE guild_id = $1 AND ($2 = FALSE OR status = 'open') "
        "ORDER BY opened_at DESC LIMIT $3",
        guild_id, only_open, limit,
    )


async def close_case(case_id: int, decided_by: str, decision: str) -> None:
    if decision not in _DECISIONS:
        raise ValueError(f"Décision inconnue : {decision}")
    await db_manager.execute(
        "UPDATE automod_cases SET status = $3, decision = $3, decided_by = $2, decided_at = NOW() "
        "WHERE id = $1 AND status = 'open'",
        case_id, decided_by, decision,
    )


async def cases_due_reminder(hours: int):
    return await db_manager.fetch(
        "SELECT * FROM automod_cases WHERE status = 'open' "
        "AND COALESCE(last_reminder_at, opened_at) < NOW() - make_interval(hours => $1)",
        hours,
    )


async def touch_reminder(case_id: int) -> None:
    await db_manager.execute("UPDATE automod_cases SET last_reminder_at = NOW() WHERE id = $1", case_id)
