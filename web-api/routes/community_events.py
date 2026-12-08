"""Événements : le site lit la base ; tout ce qui touche Discord passe par le bot.

Les dates saisies sont des heures de Paris, quel que soit le fuseau du navigateur.
"""
import json
from datetime import datetime
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field

import bot_client
import database as db
import journal
from labels import FORMER_MEMBER
from limiter import limiter
from middleware.auth_middleware import (get_current_user, get_optional_user, has_permission,
                                        require_any_permission, require_permission)
from routes.admin import _log, _log_failure

router = APIRouter(prefix="/community-events", tags=["community-events"])
PARIS = ZoneInfo("Europe/Paris")
EventId = Path(ge=1, le=2_147_483_647)
SNOWFLAKE = r"^\d{1,19}$"

_SIGNUP_REFUSALS = {
    "full": (409, "L'événement est complet."),
    "started": (409, "L'événement a commencé : les inscriptions sont closes."),
    "ended": (409, "Cet événement est terminé."),
    "cancelled": (409, "Cet événement est annulé."),
    "not_found": (404, "Événement introuvable."),
    "not_member": (403, "Rejoins d'abord le serveur Discord."),
}
_WRITE_REFUSALS = {"invalid": 422, "not_configured": 409, "failed": 502, "quota": 409, "forbidden": 403}

_SELECT = (
    "SELECT e.id, e.guild_id, e.title, e.description, e.game_key, g.name AS game_name, e.starts_at, e.ends_at, "
    "e.capacity, e.organizer_id, COALESCE(u.nickname, u.username) AS organizer_name, e.status, "
    "e.voice_channel_id, e.report, "
    "(SELECT count(*) FROM community_event_signups s WHERE s.event_id = e.id AND s.answer = 'yes') AS yes_count, "
    "(SELECT count(*) FROM community_event_signups s WHERE s.event_id = e.id AND s.answer = 'maybe') "
    "AS maybe_count, "
    "(SELECT s.answer FROM community_event_signups s WHERE s.event_id = e.id AND s.user_id = $1) AS my_answer "
    "FROM community_events e LEFT JOIN site_games g ON g.key = e.game_key "
    "LEFT JOIN user_voice_data u ON u.user_id = e.organizer_id ")


def _user_id(user: Optional[dict]) -> Optional[int]:
    return int(user["sub"]) if user else None


def _organizer_name(row) -> str | None:
    """Organisateur anonymisé par la purge RGPD (organizer_id NULL) : « Ancien membre »."""
    return FORMER_MEMBER if row["organizer_id"] is None else row["organizer_name"]


def _event(row, user: Optional[dict]) -> dict:
    voice = row["voice_channel_id"] if user else None  # lien réservé aux personnes connectées
    return {
        "id": row["id"], "title": row["title"], "description": row["description"],
        "game_key": row["game_key"], "game_name": row["game_name"],
        "starts_at": row["starts_at"].isoformat(), "ends_at": row["ends_at"].isoformat(),
        "capacity": row["capacity"], "organizer_name": _organizer_name(row) if user else None, "status": row["status"],
        "is_mine": bool(user) and row["organizer_id"] == int(user["sub"]),
        "yes_count": row["yes_count"], "maybe_count": row["maybe_count"], "my_answer": row["my_answer"],
        "voice_url": (f"https://discord.com/channels/{row['guild_id']}/{voice}"
                      if voice and row["status"] == "scheduled" else None),
    }


@router.get("")
async def list_events(user: Optional[dict] = Depends(get_optional_user)):
    upcoming = await db.fetch(
        _SELECT + "WHERE e.status = 'scheduled' AND e.ends_at > now() ORDER BY e.starts_at LIMIT 100",
        _user_id(user))
    past = await db.fetch(
        _SELECT + "WHERE e.status <> 'scheduled' OR e.ends_at <= now() ORDER BY e.starts_at DESC LIMIT 30",
        _user_id(user))
    return {"upcoming": [_event(r, user) for r in upcoming], "past": [_event(r, user) for r in past]}


# ── Administration (déclarée avant « /{event_id} ») ──────────────────────────

@router.get("/admin")
async def admin_overview(user: dict = Depends(get_current_user)):
    require_any_permission(user, "events.manage", "settings.manage")
    config = await db.fetchrow(
        "SELECT announce_channel_id, category_id, max_minutes, member_creation, member_weekly_max, "
        "member_day_max, day_max FROM community_event_config") or {}
    games = await db.fetch("SELECT key, name FROM site_games WHERE active AND NOT archived ORDER BY position")
    announce, category = config.get("announce_channel_id"), config.get("category_id")
    return {"config": {"announce_channel_id": str(announce) if announce else None,
                       "category_id": str(category) if category else None,
                       "max_minutes": config.get("max_minutes", 240),
                       "member_creation": config.get("member_creation", True),
                       "member_weekly_max": config.get("member_weekly_max", 3),
                       "member_day_max": config.get("member_day_max", 1),
                       "day_max": config.get("day_max", 3)},
            "games": [dict(g) for g in games]}


@router.get("/options")
async def options(user: dict = Depends(get_current_user)):
    """Ce que voit un membre qui propose un événement : jeux, durée maximale, création ouverte ou non."""
    config = await db.fetchrow(
        "SELECT max_minutes, member_creation, member_weekly_max, member_day_max, day_max "
        "FROM community_event_config") or {}
    games = await db.fetch("SELECT key, name FROM site_games WHERE active AND NOT archived ORDER BY position")
    staff = has_permission(user, "events.manage")
    open_to_members = bool(config.get("member_creation", True) and config.get("member_weekly_max", 3)
                           and config.get("member_day_max", 1) and config.get("day_max", 3))
    return {"max_minutes": config.get("max_minutes", 240), "can_create": staff or open_to_members,
            "games": [dict(g) for g in games]}


class ConfigIn(BaseModel):
    announce_channel_id: Optional[str] = Field(default=None, pattern=SNOWFLAKE)
    category_id: Optional[str] = Field(default=None, pattern=SNOWFLAKE)
    max_minutes: int = Field(ge=15, le=240)
    member_creation: bool = True
    member_weekly_max: int = Field(default=3, ge=0, le=50)
    member_day_max: int = Field(default=1, ge=0, le=50)
    day_max: int = Field(default=3, ge=0, le=50)


@router.put("/admin/config")
@limiter.limit("10/minute")
async def set_config(request: Request, body: ConfigIn, user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    old = await db.fetchrow(
        "SELECT announce_channel_id, category_id, max_minutes, member_creation, member_weekly_max, "
        "member_day_max, day_max FROM community_event_config") or {}
    await db.execute(
        "UPDATE community_event_config SET announce_channel_id = $1, category_id = $2, max_minutes = $3, "
        "member_creation = $4, member_weekly_max = $5, member_day_max = $6, day_max = $7",
        int(body.announce_channel_id) if body.announce_channel_id else None,
        int(body.category_id) if body.category_id else None, body.max_minutes,
        body.member_creation, body.member_weekly_max, body.member_day_max, body.day_max)
    def ident(value):
        return str(value) if value else None
    details = journal.changes(
        {"salon d'annonce": ident(old.get("announce_channel_id")), "catégorie": ident(old.get("category_id")),
         "durée maximale (min)": old.get("max_minutes"), "création par les membres": old.get("member_creation"),
         "maximum par semaine et par membre": old.get("member_weekly_max"),
         "maximum par jour et par membre": old.get("member_day_max"), "maximum par jour": old.get("day_max")},
        {"salon d'annonce": body.announce_channel_id or None, "catégorie": body.category_id or None,
         "durée maximale (min)": body.max_minutes, "création par les membres": body.member_creation,
         "maximum par semaine et par membre": body.member_weekly_max,
         "maximum par jour et par membre": body.member_day_max, "maximum par jour": body.day_max})
    if details:
        await _log("event_config_update", int(user["sub"]), details=details)
    return {"ok": True}


@router.post("/admin/announce-channel")
@limiter.limit("3/minute")
async def create_announce_channel(request: Request, user: dict = Depends(get_current_user)):
    """Crée le salon d'annonces des animations (le bot pose les droits) et le règle comme salon d'annonce."""
    require_permission(user, "settings.manage")
    actor_id = int(user["sub"])
    try:
        result = await _relay("/community-events/announce-channel", {})
        if result.get("status") != "ok":
            raise HTTPException(status_code=_WRITE_REFUSALS.get(result.get("status"), 502),
                                detail=result.get("error") or "Réponse inattendue du bot.")
    except HTTPException as exc:
        await _log_failure("event_announce_channel", actor_id, exc)
        raise
    await _log("event_announce_channel", actor_id, details={"salon": result["name"], "id": str(result["id"])})
    return {"id": result["id"], "name": result["name"]}


@router.get("/{event_id}/transcript")
async def get_transcript(event_id: int = EventId, user: dict = Depends(get_current_user)):
    """Transcription du fil d'une annonce (gardée 90 jours), pour le staff des événements."""
    require_permission(user, "events.manage")
    row = await db.fetchrow(
        "SELECT title, transcript, transcript_at, thread_id FROM community_events WHERE id = $1", event_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")
    raw = row["transcript"]
    entries = json.loads(raw) if isinstance(raw, str) else raw
    return {"title": row["title"], "available": entries is not None, "entries": entries or [],
            "at": row["transcript_at"].isoformat() if row["transcript_at"] else None,
            "thread_open": row["thread_id"] is not None}


# ── Un événement ─────────────────────────────────────────────────────────────

@router.get("/{event_id}")
async def get_event(event_id: int = EventId, user: Optional[dict] = Depends(get_optional_user)):
    row = await db.fetchrow(_SELECT + "WHERE e.id = $2", _user_id(user), event_id)
    if not row:
        raise HTTPException(status_code=404, detail="Événement introuvable.")
    report = row["report"]
    report = json.loads(report) if isinstance(report, str) else report
    signups, attendees = [], []
    if user:  # les pseudos ne sont montrés qu'aux personnes connectées
        signups = await db.fetch(
            "SELECT s.answer, COALESCE(u.nickname, u.username, 'Membre') AS name FROM community_event_signups s "
            "LEFT JOIN user_voice_data u ON u.user_id = s.user_id WHERE s.event_id = $1 ORDER BY s.signed_at",
            event_id)
        if report and report["attended"]:
            known = await db.fetch(
                "SELECT user_id, COALESCE(nickname, username) AS name FROM user_voice_data "
                "WHERE user_id = ANY($1::bigint[])", report["attended"])
            names = {r["user_id"]: r["name"] for r in known}
            attendees = [names.get(u) or "Membre" for u in report["attended"]]
    event = _event(row, user)
    event["signups"] = [dict(s) for s in signups]
    event["can_manage"] = has_permission(user, "events.manage")
    event["can_edit"] = event["can_manage"] or event["is_mine"]
    event["report"] = None if not report else {
        "attended_count": len(report["attended"]), "attendees": attendees,
        "yes_total": report["yes_total"], "yes_attended": report["yes_attended"],
        "peak": report["peak"], "duration_seconds": report["duration_seconds"]}
    return event


async def _relay(path: str, payload: dict) -> dict:
    # Une annulation ou un report prévient chaque inscrit en MP : le bot peut mettre du temps.
    result = await bot_client.bot_post(path, json=payload, timeout=60)
    if result is None:
        raise HTTPException(status_code=502,
                            detail="Le bot est injoignable : vérifie la liste avant de réessayer.")
    return result


async def _write(path: str, payload: dict) -> dict:
    result = await _relay(path, payload)
    if result.get("status") != "ok":
        raise HTTPException(status_code=_WRITE_REFUSALS.get(result.get("status"), 502),
                            detail=result.get("error") or "Réponse inattendue du bot.")
    return {"id": result["id"]}


async def _write_logged(action: str, organizer: int | None, actor: int, path: str, payload: dict, details: dict) -> dict:
    """``_write`` ; une ligne de journal seulement quand l'acteur n'est pas l'organisateur (staff)."""
    staff_on_other = organizer is not None and organizer != actor
    try:
        result = await _write(path, payload)
    except HTTPException as exc:
        if staff_on_other:
            await _log_failure(action, actor, exc, organizer, details)
        raise
    if staff_on_other:
        await _log(action, actor, organizer, details)
    return result


class SignupIn(BaseModel):
    answer: Literal["yes", "maybe", "no"]


@router.put("/{event_id}/signup")
@limiter.limit("10/minute")
async def signup(request: Request, body: SignupIn, event_id: int = EventId,
                 user: dict = Depends(get_current_user)):
    result = await _relay(f"/community-events/{event_id}/signup",
                          {"user_id": int(user["sub"]), "answer": body.answer})
    if result.get("status") != "ok":
        code, detail = _SIGNUP_REFUSALS.get(result.get("status"), (502, "Réponse inattendue du bot."))
        raise HTTPException(status_code=code, detail=detail)
    return {"ok": True}


def _paris_iso(value: datetime) -> str:
    """Heure de Paris saisie sans fuseau ; un fuseau explicite est respecté."""
    return (value if value.tzinfo else value.replace(tzinfo=PARIS)).isoformat()


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    game_key: Optional[str] = Field(default=None, max_length=32)
    starts_at: datetime
    minutes: int = Field(ge=15, le=240)
    capacity: Optional[int] = Field(default=None, ge=1, le=99)


class EventPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    game_key: Optional[str] = Field(default=None, max_length=32)
    starts_at: Optional[datetime] = None
    minutes: Optional[int] = Field(default=None, ge=15, le=240)
    capacity: Optional[int] = Field(default=None, ge=1, le=99)


async def _own_or_staff(user: dict, event_id: int) -> int | None:
    """Staff (``events.manage``) : tout événement ; sinon seulement le sien. Le bot revérifie.

    Renvoie l'organisateur (``None`` si l'événement n'existe pas, le bot répondra) pour le journal.
    """
    if has_permission(user, "events.manage"):
        try:
            return await db.fetchval("SELECT organizer_id FROM community_events WHERE id = $1", event_id)
        except Exception:  # le journal ne bloque jamais l'action du staff
            return None
    row = await db.fetchrow("SELECT organizer_id FROM community_events WHERE id = $1", event_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Événement introuvable.")
    organizer = row["organizer_id"]
    # Organisateur anonymisé (NULL) : jamais l'organisateur, seul le staff garde la main.
    if organizer is None or organizer != int(user["sub"]):
        raise HTTPException(status_code=403, detail="Seuls l'organisateur et le staff peuvent changer cet événement.")
    return organizer


# Tout membre connecté propose un événement : l'identité vient de la session, les limites et le filtre
# des membres sont appliqués par le bot (le staff, droit ``events.manage``, n'y est pas soumis).
@router.post("")
@limiter.limit("5/minute")
async def create_event(request: Request, body: EventIn, user: dict = Depends(get_current_user)):
    return await _write("/community-events", {
        **body.model_dump(exclude={"starts_at"}), "starts_at": _paris_iso(body.starts_at),
        "actor_id": int(user["sub"])})


@router.patch("/{event_id}")
@limiter.limit("10/minute")
async def update_event(request: Request, body: EventPatch, event_id: int = EventId,
                       user: dict = Depends(get_current_user)):
    organizer = await _own_or_staff(user, event_id)
    # Seuls les champs envoyés changent ; ``null`` efface le jeu ou la limite de places.
    changes = body.model_dump(exclude_unset=True)
    for key in ("title", "description", "starts_at", "minutes"):
        if changes.get(key) is None:
            changes.pop(key, None)
    if "starts_at" in changes:
        changes["starts_at"] = _paris_iso(changes["starts_at"])
    actor = int(user["sub"])
    return await _write_logged("community_event_update", organizer, actor,
                               f"/community-events/{event_id}/update", {**changes, "actor_id": actor},
                               {"champs": sorted(changes)})


@router.post("/{event_id}/cancel")
@limiter.limit("5/minute")
async def cancel_event(request: Request, event_id: int = EventId, user: dict = Depends(get_current_user)):
    organizer = await _own_or_staff(user, event_id)
    actor = int(user["sub"])
    return await _write_logged("community_event_cancel", organizer, actor,
                               f"/community-events/{event_id}/cancel", {"actor_id": actor}, {})
