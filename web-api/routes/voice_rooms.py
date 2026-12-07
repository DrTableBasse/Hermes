"""Salons vocaux loués : le site lit la base, le bot seul débite et touche aux salons."""
import json

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import bot_client
import database as db
import journal
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_any_permission, require_permission
from routes.admin import _log, _log_failure

router = APIRouter(prefix="/voice-rooms", tags=["voice-rooms"])

_REFUSALS = {
    "funds": (409, "Tu n'as pas assez de WafiPièces."),
    "too_far": (409, "Tu ne peux pas payer plus de 4 semaines d'avance."),
    "banned": (403, "La location de salon t'est interdite."),
    "not_found": (404, "Aucun salon en location."),
    "unavailable": (409, "La location n'est plus proposée."),
    "not_member": (403, "Rejoins d'abord le serveur Discord."),
}
_SNOWFLAKE_MAX = 9_223_372_036_854_775_807


def _iso(value):
    return value.isoformat() if value else None


async def _relay(path: str, payload: dict | None = None) -> dict:
    result = await bot_client.bot_post(path, json=payload, timeout=15)
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable : vérifie ton salon avant de réessayer.")
    return result


async def _member_action(path: str, user: dict, done: str) -> dict:
    result = await _relay(path, {"user_id": int(user["sub"])})
    if result.get("status") != done:
        code, detail = _REFUSALS.get(result.get("status"), (502, "Réponse inattendue du bot."))
        raise HTTPException(status_code=code, detail=detail)
    return result


@router.get("/mine")
async def mine(user: dict = Depends(get_current_user)):
    row = await db.fetchrow(
        "SELECT id, status, expires_at, abandoned FROM voice_rentals WHERE user_id = $1 AND status <> 'ended'",
        int(user["sub"]))
    return {"rental": {**dict(row), "expires_at": _iso(row["expires_at"])} if row else None}


@router.post("/renew")
@limiter.limit("5/minute")
async def renew(request: Request, user: dict = Depends(get_current_user)):
    result = await _member_action("/voice-rooms/renew", user, "renewed")
    return {"balance": result.get("balance"), "expires_at": result.get("expires_at")}


@router.post("/abandon")
@limiter.limit("5/minute")
async def abandon(request: Request, user: dict = Depends(get_current_user)):
    await _member_action("/voice-rooms/abandon", user, "abandoned")
    return {"ok": True}


# ── Administration ───────────────────────────────────────────────────────────

@router.get("/admin")
async def admin_overview(user: dict = Depends(get_current_user)):
    require_any_permission(user, "settings.manage", "moderation.view")
    config = await db.fetchrow("SELECT category_id, max_active FROM voice_room_config")
    rentals = await db.fetch(
        "SELECT r.id, r.user_id, COALESCE(u.nickname, u.username) AS name, r.status, r.expires_at, r.abandoned, "
        "r.created_at, r.ended_at, r.end_reason FROM voice_rentals r "
        "LEFT JOIN user_voice_data u ON u.user_id = r.user_id "
        "ORDER BY (r.status = 'ended'), r.id DESC LIMIT 100")
    bans = await db.fetch(
        "SELECT b.user_id, COALESCE(u.nickname, u.username) AS name, b.banned_by, b.created_at "
        "FROM voice_rental_bans b LEFT JOIN user_voice_data u ON u.user_id = b.user_id ORDER BY b.created_at DESC")
    category = config["category_id"] if config else None
    return {
        "category_id": str(category) if category else None,
        "max_active": config["max_active"] if config else 10,
        "rentals": [{**dict(r), "user_id": str(r["user_id"]), "expires_at": _iso(r["expires_at"]),
                     "created_at": _iso(r["created_at"]), "ended_at": _iso(r["ended_at"])} for r in rentals],
        "bans": [{**dict(b), "user_id": str(b["user_id"]), "created_at": _iso(b["created_at"])} for b in bans],
    }


@router.get("/admin/{rental_id}/messages")
async def messages(rental_id: int = Path(ge=1, le=2_147_483_647),
                   before: int | None = Query(default=None, ge=1, le=_SNOWFLAKE_MAX),
                   user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    rows = await db.fetch(
        "SELECT message_id, author_id, author_name, original_content, content, attachments, created_at, "
        "edited_at, deleted_at FROM voice_rental_messages WHERE rental_id = $1 "
        "AND ($2::bigint IS NULL OR message_id < $2) ORDER BY message_id DESC LIMIT 500",
        rental_id, before)
    return JSONResponse(
        {"more": len(rows) == 500, "messages": [{
            **dict(m), "message_id": str(m["message_id"]), "author_id": str(m["author_id"]),
            "attachments": json.loads(m["attachments"]) if isinstance(m["attachments"], str) else m["attachments"],
            "created_at": _iso(m["created_at"]), "edited_at": _iso(m["edited_at"]),
            "deleted_at": _iso(m["deleted_at"])} for m in reversed(rows)]},
        headers={"Cache-Control": "private, no-store"})


class ConfigIn(BaseModel):
    category_id: str | None = Field(default=None, pattern=r"^\d{1,19}$")
    max_active: int = Field(ge=0, le=50)


@router.put("/admin/config")
async def set_config(body: ConfigIn, user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    row = await db.fetchrow("SELECT category_id, max_active FROM voice_room_config") or {}
    await db.execute("UPDATE voice_room_config SET category_id = $1, max_active = $2",
                     int(body.category_id) if body.category_id else None, body.max_active)
    old_category = row.get("category_id")
    details = journal.changes(
        {"catégorie": str(old_category) if old_category else None, "places maximum": row.get("max_active")},
        {"catégorie": body.category_id or None, "places maximum": body.max_active})
    if details:
        await _log("voice_config_update", int(user["sub"]), details=details)
    return {"ok": True}


@router.post("/admin/{rental_id}/end")
async def end(rental_id: int = Path(ge=1, le=2_147_483_647), user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    actor_id = int(user["sub"])
    owner = await db.fetchval("SELECT user_id FROM voice_rentals WHERE id = $1", rental_id)
    details = {"location": rental_id}
    try:
        result = await _relay(f"/voice-rooms/{rental_id}/end")
        if not result.get("ended"):
            raise HTTPException(status_code=409, detail="Location déjà terminée, ou salon impossible à supprimer.")
    except HTTPException as exc:
        await _log_failure("voice_rental_end", actor_id, exc, owner, details)
        raise
    await _log("voice_rental_end", actor_id, owner, details)
    return {"ok": True}


@router.put("/admin/bans/{user_id}")
async def ban(user_id: int = Path(ge=1, le=_SNOWFLAKE_MAX), user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    added = await db.fetchval("INSERT INTO voice_rental_bans (user_id, banned_by) VALUES ($1, $2) "
                              "ON CONFLICT (user_id) DO NOTHING RETURNING user_id", user_id, user["sub"])
    if added is not None:  # déjà banni : rien n'a changé, pas de ligne
        await _log("voice_ban_add", int(user["sub"]), user_id)
    return {"ok": True}


@router.delete("/admin/bans/{user_id}")
async def unban(user_id: int = Path(ge=1, le=_SNOWFLAKE_MAX), user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    removed = await db.fetchval("DELETE FROM voice_rental_bans WHERE user_id = $1 RETURNING user_id", user_id)
    if removed is not None:  # pas banni : rien n'a changé, pas de ligne
        await _log("voice_ban_remove", int(user["sub"]), user_id)
    return {"ok": True}
