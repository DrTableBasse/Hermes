"""Automod : réglages, journal et cas, pour la page d'administration du site.

Les réglages s'écrivent directement en base (même table que le bot) puis le bot est prévenu
(`POST /automod/reload`). Les actions sur Discord (lever le mute, exclure, audit du rôle) passent par
l'API interne du bot.
"""
import os
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import bot_client
import database as db
import journal
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_permission
from routes.admin import _log

router = APIRouter(prefix="/automod", tags=["automod"])

DiscordId = Annotated[str, Field(pattern=r"^\d{1,20}$")]
Word = Annotated[str, Field(min_length=1, max_length=64)]

DEFAULTS = {
    "enabled": True, "words_enabled": True, "spam_enabled": True, "mentions_enabled": True,
    "invites_enabled": True, "raid_enabled": True, "blocked_words": [], "max_mentions": 10,
    "spam_threshold": 6, "spam_window_seconds": 2, "strike_threshold": 5, "strike_window_days": 7,
    "mute_role_id": 777129457227923456, "invite_whitelist": [], "exempt_channel_ids": [],
    "exempt_role_ids": [], "log_channel_id": None, "raid_threshold": 8, "raid_window_seconds": 60,
    "raid_account_age_days": 7, "reminder_hours": 24, "audit_excluded_category_ids": [],
}
_ID_FIELDS = {"mute_role_id", "log_channel_id"}
# Un null explicite vide ces champs ; ailleurs il est ignoré. Le rôle mute, lui, ne se vide pas : le bot
# prendrait de toute façon celui d'origine.
_NULLABLE = {"log_channel_id"}
_ID_LIST_FIELDS = {"exempt_channel_ids", "exempt_role_ids", "audit_excluded_category_ids"}


class ConfigUpdate(BaseModel):
    """Mise à jour partielle : seuls les champs fournis sont écrits."""
    enabled: Optional[bool] = None
    words_enabled: Optional[bool] = None
    spam_enabled: Optional[bool] = None
    mentions_enabled: Optional[bool] = None
    invites_enabled: Optional[bool] = None
    raid_enabled: Optional[bool] = None
    blocked_words: Optional[list[Word]] = Field(None, max_length=200)
    max_mentions: Optional[int] = Field(None, ge=1, le=50)
    spam_threshold: Optional[int] = Field(None, ge=2, le=50)
    spam_window_seconds: Optional[int] = Field(None, ge=1, le=30)
    strike_threshold: Optional[int] = Field(None, ge=1, le=50)
    strike_window_days: Optional[int] = Field(None, ge=1, le=90)
    mute_role_id: Optional[DiscordId] = None
    invite_whitelist: Optional[list[Word]] = Field(None, max_length=50)
    exempt_channel_ids: Optional[list[DiscordId]] = Field(None, max_length=100)
    exempt_role_ids: Optional[list[DiscordId]] = Field(None, max_length=100)
    log_channel_id: Optional[DiscordId] = None
    raid_threshold: Optional[int] = Field(None, ge=2, le=100)
    raid_window_seconds: Optional[int] = Field(None, ge=10, le=3600)
    raid_account_age_days: Optional[int] = Field(None, ge=1, le=90)
    reminder_hours: Optional[int] = Field(None, ge=1, le=168)
    audit_excluded_category_ids: Optional[list[DiscordId]] = Field(None, max_length=100)


def _guild_id() -> int:
    raw = os.getenv("GUILD_ID", "")
    if not raw.isdigit():
        raise HTTPException(status_code=503, detail="GUILD_ID non configuré")
    return int(raw)


def _serialize_config(values: dict) -> dict:
    out = dict(values)
    for key in _ID_FIELDS:
        out[key] = str(out[key]) if out.get(key) is not None else None
    for key in _ID_LIST_FIELDS:
        out[key] = [str(i) for i in (out.get(key) or [])]
    for key in ("blocked_words", "invite_whitelist"):
        out[key] = list(out.get(key) or [])
    return out


async def _actor_name(user: dict) -> str:
    row = await db.fetchrow(
        "SELECT COALESCE(nickname, username) AS name FROM user_voice_data WHERE user_id = $1",
        int(user["sub"]),
    )
    return (row["name"] if row and row["name"] else str(user["sub"]))[:100]


@router.get("/config")
async def get_config(user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    row = await db.fetchrow("SELECT * FROM automod_config WHERE guild_id = $1", _guild_id())
    values = dict(DEFAULTS)
    if row:
        values.update({k: row[k] for k in DEFAULTS if k in row and row[k] is not None})
    return _serialize_config(values)


@router.put("/config")
async def put_config(body: ConfigUpdate, user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in _NULLABLE}
    if changes:
        names = list(changes)  # noms issus du modèle, jamais de la requête
        row = await db.fetchrow("SELECT * FROM automod_config WHERE guild_id = $1", _guild_id())
        before = dict(DEFAULTS)
        if row:
            before.update({k: row[k] for k in DEFAULTS if k in row and row[k] is not None})
        values = [
            (int(v) if v is not None else None) if k in _ID_FIELDS else [int(i) for i in v] if k in _ID_LIST_FIELDS else v
            for k, v in changes.items()
        ]
        placeholders = ", ".join(f"${i + 2}" for i in range(len(names)))
        updates = ", ".join(f"{n} = EXCLUDED.{n}" for n in names)
        await db.execute(
            f"INSERT INTO automod_config (guild_id, {', '.join(names)}) VALUES ($1, {placeholders}) "
            f"ON CONFLICT (guild_id) DO UPDATE SET {updates}, updated_at = NOW()",
            _guild_id(), *values,
        )
        after = _serialize_config({**before, **dict(zip(names, values))})
        before = _serialize_config(before)
        details = journal.changes({k: before[k] for k in names}, {k: after[k] for k in names})
        if details:
            await _log("automod_config_update", int(user["sub"]), details=details)
    reloaded = await bot_client.bot_post("/automod/reload") is not None
    return {"ok": True, "reloaded": reloaded}


@router.get("/logs")
async def list_logs(page: int = Query(1, ge=1), limit: int = Query(25, ge=1, le=100),
                    user_id: Optional[int] = Query(None), user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    args: list = [_guild_id()]
    where = "WHERE l.guild_id = $1"
    if user_id is not None:
        args.append(user_id)
        where += f" AND l.user_id = ${len(args)}"
    rows = await db.fetch(
        f"""
        SELECT l.id, l.user_id, COALESCE(v.nickname, v.username, l.user_id::text) AS username,
               l.action, l.reason, l.channel_id, l.created_at
        FROM automod_logs l
        LEFT JOIN user_voice_data v ON v.user_id = l.user_id
        {where}
        ORDER BY l.created_at DESC
        LIMIT ${len(args) + 1} OFFSET ${len(args) + 2}
        """,
        *args, limit, (page - 1) * limit,
    )
    total = await db.fetchval(f"SELECT COUNT(*) FROM automod_logs l {where}", *args) or 0
    return {
        "logs": [{
            "id": r["id"], "user_id": str(r["user_id"]), "username": r["username"],
            "action": r["action"], "reason": r["reason"],
            "channel_id": str(r["channel_id"]) if r["channel_id"] else None,
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        } for r in rows],
        "total": int(total), "page": page, "limit": limit,
    }


@router.get("/cases")
async def list_cases(status: str = Query("open", pattern="^(open|all)$"),
                     user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    rows = await db.fetch(
        """
        SELECT c.id, c.user_id, COALESCE(v.nickname, v.username, c.user_id::text) AS username,
               c.ticket_channel_id, c.status, c.opened_at, c.decided_at, c.decided_by, c.decision
        FROM automod_cases c
        LEFT JOIN user_voice_data v ON v.user_id = c.user_id
        WHERE c.guild_id = $1 AND ($2 = 'all' OR c.status = 'open')
        ORDER BY c.opened_at DESC
        LIMIT 100
        """,
        _guild_id(), status,
    )

    def iso(value):
        return value.isoformat() if value else None

    return {"cases": [{
        "id": r["id"], "user_id": str(r["user_id"]), "username": r["username"],
        "ticket_channel_id": str(r["ticket_channel_id"]) if r["ticket_channel_id"] else None,
        "status": r["status"], "opened_at": iso(r["opened_at"]), "decided_at": iso(r["decided_at"]),
        "decided_by": r["decided_by"], "decision": r["decision"],
    } for r in rows]}


async def _decide(case_id: int, action: str, user: dict) -> dict:
    require_permission(user, "moderation.act")
    case = await db.fetchrow("SELECT id, status, user_id FROM automod_cases WHERE id = $1", case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Cas introuvable")
    name = f"automod_case_{action}"
    target = case.get("user_id")
    result = await bot_client.bot_post(
        f"/automod/cases/{case_id}/{action}", json={"actor_name": await _actor_name(user)}, timeout=10,
    )
    if result is None:
        await _log(name, int(user["sub"]), target, {"cas": case_id, "error": "Le bot est injoignable"},
                   success=False)
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    ok = bool(result.get("ok"))
    if ok:
        await _log(name, int(user["sub"]), target, {"cas": case_id})
    else:
        await _log(name, int(user["sub"]), target, {"cas": case_id, "error": "Refusé par le bot"}, success=False)
    return {"ok": ok}


@router.post("/cases/{case_id}/lift")
async def lift_case(case_id: int, user: dict = Depends(get_current_user)):
    return await _decide(case_id, "lift", user)


@router.post("/cases/{case_id}/kick")
async def kick_case(case_id: int, user: dict = Depends(get_current_user)):
    return await _decide(case_id, "kick", user)


@router.get("/audit")
async def audit(user: dict = Depends(get_current_user)):
    require_permission(user, "moderation.view")
    result = await bot_client.bot_get("/automod/audit", timeout=15)
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    return result


@router.post("/audit/fix")
async def audit_fix(user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    result = await bot_client.bot_post(
        "/automod/audit/fix", json={"actor_name": await _actor_name(user)}, timeout=60,
    )
    if result is None:
        await _log("automod_audit_fix", int(user["sub"]), details={"error": "Le bot est injoignable"},
                   success=False)
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    fixed = result.get("fixed")
    if isinstance(fixed, list):
        await _log("automod_audit_fix", int(user["sub"]), details={"salons corrigés": len(fixed)})
    else:
        await _log("automod_audit_fix", int(user["sub"]),
                   details={"error": str(result.get("error") or "Réponse inattendue du bot")}, success=False)
    return result


class Phrase(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@router.post("/test-phrase")
@limiter.limit("20/minute")
async def test_phrase(request: Request, body: Phrase, user: dict = Depends(get_current_user)):
    """Aperçu : cette phrase serait-elle supprimée ? Rien n'est écrit ni gardé."""
    require_permission(user, "moderation.view")
    answer = await bot_client.bot_post("/automod/test-phrase", json={"content": body.content}, timeout=5)
    if answer is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    return answer
