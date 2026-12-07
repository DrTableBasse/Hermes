"""Modération (suite) : rapport, comptes à vérifier et contestations, pour la page d'administration.

Les lectures viennent de la base ; les décisions passent par l'API interne du bot (elles agissent sur Discord).
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

import bot_client
import database as db
from middleware.auth_middleware import get_current_user, require_permission
from routes.admin import _log
from routes.automod import _actor_name, _guild_id

router = APIRouter(prefix="/modsuite", tags=["modsuite"])


def _iso(value):
    return value.isoformat() if value else None


@router.get("/report")
async def report(user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    result = await bot_client.bot_get("/moderation/report", timeout=15)
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    return result


@router.get("/appeals")
async def list_appeals(status: Literal["open", "all"] = Query("open"), user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    rows = await db.fetch(
        """
        SELECT a.id, a.user_id, COALESCE(v.nickname, v.username, a.user_id::text) AS username,
               a.ticket_channel_id, a.status, a.reason, a.opened_at, a.decided_at, a.decided_by
        FROM appeals a
        LEFT JOIN user_voice_data v ON v.user_id = a.user_id
        WHERE a.guild_id = $1 AND ($2 = 'all' OR a.status = 'open')
        ORDER BY a.opened_at DESC
        LIMIT 100
        """,
        _guild_id(), status,
    )
    return {"appeals": [{
        "id": r["id"], "user_id": str(r["user_id"]), "username": r["username"],
        "ticket_channel_id": str(r["ticket_channel_id"]) if r["ticket_channel_id"] else None,
        "status": r["status"], "reason": r["reason"], "opened_at": _iso(r["opened_at"]),
        "decided_at": _iso(r["decided_at"]), "decided_by": r["decided_by"],
    } for r in rows]}


@router.get("/checks")
async def list_checks(status: Literal["pending", "all"] = Query("pending"), user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    rows = await db.fetch(
        """
        SELECT c.id, c.user_id, COALESCE(v.nickname, v.username, c.user_id::text) AS username,
               c.reasons, c.status, c.created_at, c.decided_at, c.decided_by
        FROM member_checks c
        LEFT JOIN user_voice_data v ON v.user_id = c.user_id
        WHERE c.guild_id = $1 AND ($2 = 'all' OR c.status = 'pending')
        ORDER BY c.created_at DESC
        LIMIT 100
        """,
        _guild_id(), status,
    )
    return {"checks": [{
        "id": r["id"], "user_id": str(r["user_id"]), "username": r["username"],
        "reasons": list(r["reasons"] or []), "status": r["status"], "created_at": _iso(r["created_at"]),
        "decided_at": _iso(r["decided_at"]), "decided_by": r["decided_by"],
    } for r in rows]}


async def _relay(path: str, user: dict, table: str, item_id: int, label: str, action_type: str) -> dict:
    require_permission(user, "moderation.act")
    row = await db.fetchrow(f"SELECT user_id FROM {table} WHERE id = $1", item_id)  # table : constante
    target = row["user_id"] if row else None
    actor_id = int(user["sub"])
    result = await bot_client.bot_post(path, json={"actor_name": await _actor_name(user)}, timeout=15)
    if result is None:
        await _log(action_type, actor_id, target, {label: item_id, "error": "Le bot est injoignable"},
                   success=False)
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    if result.get("ok", True):
        await _log(action_type, actor_id, target, {label: item_id})
    else:
        await _log(action_type, actor_id, target,
                   {label: item_id, "error": str(result.get("outcome") or "Refusé par le bot")}, success=False)
    return result


@router.post("/appeals/{appeal_id}/{action}")
async def decide_appeal(appeal_id: int, action: Literal["accept", "reject"], user: dict = Depends(get_current_user)):
    return await _relay(f"/moderation/appeals/{appeal_id}/{action}", user, "appeals", appeal_id,
                        "contestation", f"appeal_{action}")


@router.post("/checks/{check_id}/{action}")
async def decide_check(check_id: int, action: Literal["approve", "kick"], user: dict = Depends(get_current_user)):
    return await _relay(f"/moderation/checks/{check_id}/{action}", user, "member_checks", check_id,
                        "vérification", f"member_check_{action}")
