"""« Qui joue ce soir ? » : annonces de parties, « Je viens » et présence par jeu.

Aucun message Discord n'est jamais envoyé depuis ces routes. Le rôle du membre et les compteurs de
joueurs en ligne viennent de l'API interne du bot ; si elle est muette, la lecture reste possible
(compteurs masqués) mais publier ou rejoindre est refusé (503) : le rôle ne peut pas être vérifié.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from asyncpg import UniqueViolationError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

import database as db
import push_jobs
from bot_client import bot_get, cached
from limiter import limiter
from routes import admin
from middleware.auth_middleware import get_current_user, get_optional_user, has_permission

router = APIRouter(prefix="/lfg", tags=["lfg"])

GRACE = "interval '2 hours'"          # une annonce reste visible 2 h après son heure de départ
MAX_AHEAD = timedelta(hours=24)
MAX_PAST = timedelta(minutes=15)

_ACTIVE = f"p.cancelled_at IS NULL AND p.starts_at + {GRACE} > now()"
_NAME = "COALESCE(v.nickname, v.username, p.user_id::text)"


class LfgCreate(BaseModel):
    game_key: str = Field(pattern=r"^[a-z0-9-]{1,32}$")
    starts_at: datetime
    slots: int = Field(ge=1, le=9)
    note: Optional[str] = Field(default=None, max_length=140)

    @field_validator("note")
    @classmethod
    def _blank_note_is_none(cls, v):
        v = (v or "").strip()
        return v or None


async def _member_games(user_id: int) -> Optional[list[str]]:
    """Jeux dont le membre détient le rôle ; ``None`` si le bot est injoignable."""
    body = await bot_get(f"/discord/members/{user_id}/games")
    return None if body is None else list(body.get("games", []))


async def _require_game_role(user_id: int, game_key: str) -> None:
    games = await _member_games(user_id)
    if games is None:
        raise HTTPException(status_code=503, detail="Hermes ne répond pas : impossible de vérifier votre rôle pour l'instant")
    if game_key not in games:
        raise HTTPException(status_code=403, detail="Il faut avoir le rôle du jeu pour participer")


def _serialize(row: dict, joiners: list[dict], viewer: Optional[int]) -> dict:
    taken = len(joiners)
    return {
        "id": row["id"],
        "game_key": row["game_key"],
        "user_id": str(row["user_id"]),
        "username": row["username"],
        "avatar": row.get("avatar"),
        "starts_at": row["starts_at"].isoformat(),
        "slots": row["slots"],
        "slots_left": max(0, row["slots"] - taken),
        "note": row["note"],
        "joiners": [{"user_id": str(j["user_id"]), "username": j["username"]} for j in joiners],
        "mine": viewer is not None and row["user_id"] == viewer,
        "joined": viewer is not None and any(j["user_id"] == viewer for j in joiners),
    }


async def _load_posts(extra_where: str = "", *args) -> list[dict]:
    rows = await db.fetch(
        f"""SELECT p.id, p.game_key, p.user_id, p.starts_at, p.slots, p.note,
                   {_NAME} AS username, v.discord_avatar AS avatar
              FROM lfg_posts p LEFT JOIN user_voice_data v ON v.user_id = p.user_id
             WHERE {_ACTIVE} {extra_where}
             ORDER BY p.starts_at, p.id""",
        *args,
    )
    return rows


async def _load_joiners(post_ids: list[int]) -> dict[int, list[dict]]:
    if not post_ids:
        return {}
    rows = await db.fetch(
        """SELECT j.post_id, j.user_id, COALESCE(v.nickname, v.username, j.user_id::text) AS username
             FROM lfg_joins j LEFT JOIN user_voice_data v ON v.user_id = j.user_id
            WHERE j.post_id = ANY($1::bigint[]) ORDER BY j.joined_at""",
        post_ids,
    )
    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(r["post_id"], []).append(r)
    return out


def _viewer_id(user: Optional[dict]) -> Optional[int]:
    return int(user["sub"]) if user and user.get("sub") else None


@router.get("")
@limiter.limit("60/minute")
async def list_board(request: Request, user: Optional[dict] = Depends(get_optional_user)):
    """Annonces actives, joueurs en ligne par jeu (nombre seulement) et, si connecté, ses jeux."""
    viewer = _viewer_id(user)
    posts = await _load_posts()
    joiners = await _load_joiners([p["id"] for p in posts])

    presence = await cached("lfg:presence", 60, lambda: bot_get("/discord/games/presence"))
    my_games = None
    if viewer is not None:
        body = await cached(f"lfg:games:{viewer}", 60, lambda: bot_get(f"/discord/members/{viewer}/games"))
        my_games = None if body is None else list(body.get("games", []))
    return {
        "posts": [_serialize(p, joiners.get(p["id"], []), viewer) for p in posts],
        "presence": None if presence is None else [
            {"key": g["key"], "online": g["online"]} for g in presence.get("games", [])
        ],
        "my_games": my_games,
        "viewer": None if viewer is None else str(viewer),
    }


@router.post("")
@limiter.limit("10/minute")
async def create_post(request: Request, body: LfgCreate, background: BackgroundTasks,
                      user: dict = Depends(get_current_user)):
    uid = int(user["sub"])
    if body.starts_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="L'heure de départ doit porter un fuseau horaire")
    now = datetime.now(timezone.utc)
    if body.starts_at < now - MAX_PAST or body.starts_at > now + MAX_AHEAD:
        raise HTTPException(status_code=422, detail="Le départ doit être dans les 24 prochaines heures")
    if not await db.fetchrow("SELECT key FROM site_games WHERE key = $1 AND COALESCE(archived, FALSE) = FALSE",
                             body.game_key):
        raise HTTPException(status_code=404, detail="Jeu inconnu")
    await _require_game_role(uid, body.game_key)

    # Les annonces expirées ne bloquent pas : elles sont annulées avant l'insertion.
    await db.execute(
        f"""UPDATE lfg_posts p SET cancelled_at = now()
             WHERE p.user_id = $1 AND p.game_key = $2 AND p.cancelled_at IS NULL
               AND p.starts_at + {GRACE} <= now()""",
        uid, body.game_key,
    )
    try:
        row = await db.fetchrow(
            """INSERT INTO lfg_posts (game_key, user_id, starts_at, slots, note)
               VALUES ($1, $2, $3, $4, $5) RETURNING id""",
            body.game_key, uid, body.starts_at, body.slots, body.note,
        )
    except UniqueViolationError:
        raise HTTPException(status_code=409, detail="Vous avez déjà une annonce active pour ce jeu")
    posts = await _load_posts("AND p.id = $1", row["id"])
    # Push aux abonnés du jeu (choix volontaire de chacun), après la réponse : jamais de ping Discord.
    background.add_task(push_jobs.notify_lfg, {
        "id": row["id"], "game_key": body.game_key, "user_id": uid, "slots": body.slots,
        "starts_at": body.starts_at.isoformat(),
        "username": posts[0]["username"] if posts else str(uid),
    })
    return _serialize(posts[0], [], uid) if posts else {"id": row["id"]}


@router.delete("/{post_id}")
@limiter.limit("10/minute")
async def cancel_post(request: Request, post_id: int, user: dict = Depends(get_current_user)):
    row = await db.fetchrow("SELECT user_id FROM lfg_posts WHERE id = $1 AND cancelled_at IS NULL", post_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Annonce introuvable")
    if row["user_id"] != int(user["sub"]) and not has_permission(user, "games.manage"):
        raise HTTPException(status_code=403, detail="Seul l'auteur peut annuler cette annonce")
    await db.execute("UPDATE lfg_posts SET cancelled_at = now() WHERE id = $1", post_id)
    if row["user_id"] != int(user["sub"]):
        await admin._log("lfg_cancel", int(user["sub"]), row["user_id"], {"annonce": post_id})
    return {"ok": True}


_POST_BY_ID = (f"SELECT id, game_key, user_id, slots FROM lfg_posts WHERE id = $1 "
               f"AND cancelled_at IS NULL AND starts_at + {GRACE} > now()")


@router.post("/{post_id}/join")
@limiter.limit("10/minute")
async def join_post(request: Request, post_id: int, user: dict = Depends(get_current_user)):
    uid = int(user["sub"])
    post = await db.fetchrow(_POST_BY_ID, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Annonce introuvable")
    await _require_game_role(uid, post["game_key"])

    # Le verrou sérialise les demandes sur une même annonce : la dernière place n'est prise qu'une fois.
    async with db.get_conn() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", post_id)
            current = await conn.fetchrow(_POST_BY_ID, post_id)
            if current is None:
                raise HTTPException(status_code=404, detail="Annonce introuvable")
            if current["user_id"] == uid:
                raise HTTPException(status_code=409, detail="C'est votre annonce")
            taken = await conn.fetchval("SELECT COUNT(*) FROM lfg_joins WHERE post_id = $1", post_id)
            if taken >= current["slots"]:
                raise HTTPException(status_code=409, detail="Cette annonce est complète")
            result = await conn.execute(
                "INSERT INTO lfg_joins (post_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                post_id, uid,
            )
    if str(result).endswith(" 0"):
        raise HTTPException(status_code=409, detail="Vous venez déjà")
    return {"ok": True}


@router.delete("/{post_id}/join")
@limiter.limit("10/minute")
async def leave_post(request: Request, post_id: int, user: dict = Depends(get_current_user)):
    await db.execute("DELETE FROM lfg_joins WHERE post_id = $1 AND user_id = $2", post_id, int(user["sub"]))
    return {"ok": True}
