"""Anniversaire du membre connecté : jour et mois seulement.

Les règles (date valide, un changement tous les 30 jours) sont dans la fonction SQL
``birthday_set`` ; le bot seul fête et paie.
"""
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import database as db
from limiter import limiter
from middleware.auth_middleware import get_current_user

router = APIRouter(prefix="/birthday", tags=["birthday"])
PARIS = ZoneInfo("Europe/Paris")


class Birthday(BaseModel):
    day: int = Field(ge=1, le=31)
    month: int = Field(ge=1, le=12)


@router.get("/me")
async def get_birthday(user: dict = Depends(get_current_user)):
    row = await db.fetchrow(
        "SELECT b.day, b.month, COALESCE(c.changed_at, b.updated_at) + INTERVAL '30 days' AS next_change "
        "FROM birthdays b LEFT JOIN birthday_changes c ON c.user_id = b.user_id WHERE b.user_id = $1",
        int(user["sub"]))
    if not row:
        return {"birthday": None}
    return {"birthday": {"day": row["day"], "month": row["month"], "next_change": row["next_change"].isoformat()}}


@router.put("/me")
@limiter.limit("5/minute")
async def put_birthday(request: Request, body: Birthday, user: dict = Depends(get_current_user)):
    row = await db.fetchrow("SELECT * FROM birthday_set($1, $2, $3)", int(user["sub"]), body.day, body.month)
    if row["status"] == "invalid":
        raise HTTPException(status_code=422, detail="Date impossible : ce jour n'existe pas dans ce mois.")
    if row["status"] == "too_soon":
        raise HTTPException(
            status_code=409,
            detail="La date ne se modifie qu'une fois tous les 30 jours. Prochain changement possible "
                   f"le {row['next_change'].astimezone(PARIS):%d/%m/%Y à %H:%M}.")
    return {"status": row["status"]}


@router.delete("/me")
@limiter.limit("5/minute")
async def delete_birthday(request: Request, user: dict = Depends(get_current_user)):
    await db.execute("DELETE FROM birthdays WHERE user_id = $1", int(user["sub"]))
    return {"ok": True}
