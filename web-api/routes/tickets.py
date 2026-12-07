"""Tickets : historique (global pour les admins, personnel pour chaque membre), types du panneau,
ouverture d'un ticket depuis le site (le bot crée le salon) et administration des types."""
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
import base64
import re

from starlette.datastructures import UploadFile
from pydantic import BaseModel, Field, field_validator

import bot_client
import database as db
import journal
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_permission
from routes.admin import _log, _log_failure
from routes.automod import _guild_id
from routes.media import _capped_form, _too_large

# Origine opaque, aucun script, aucune ressource externe : seul le style en ligne du bot passe.
TRANSCRIPT_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
TRANSCRIPT_HEADERS = {
    "Content-Security-Policy": TRANSCRIPT_CSP,
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, no-store",
}

router = APIRouter(prefix="/tickets", tags=["tickets"])

_STATUS = "^(all|open|closed)$"

_COLUMNS = """
    t.id,
    t.ticket_number,
    t.user_id,
    COALESCE(v.nickname, v.username, t.user_id::text) AS username,
    t.subject,
    t.status,
    t.created_at,
    t.closed_at,
    (t.transcript_html IS NOT NULL) AS has_transcript,
    t.last_author_is_owner,
    t.last_staff_message_id,
    t.owner_read_message_id
"""


def _awaiting(r) -> str | None:
    """Qui doit répondre : « staff » (le membre a parlé en dernier ou personne encore) ou « member »."""
    if r["status"] != "open":
        return None
    return "member" if r.get("last_author_is_owner") is False else "staff"


def _unread(r) -> bool:
    """Le staff a écrit depuis la dernière ouverture de la discussion par le membre."""
    staff, read = r.get("last_staff_message_id"), r.get("owner_read_message_id")
    return staff is not None and (read is None or staff > read)


def _serialize(r) -> dict:
    return {
        "id":            r["id"],
        "ticket_number": r["ticket_number"],
        "user_id":       str(r["user_id"]),
        "username":      r["username"],
        "subject":       r["subject"],
        "status":        r["status"],
        "created_at":    r["created_at"].isoformat() if r["created_at"] else None,
        "closed_at":     r["closed_at"].isoformat() if r["closed_at"] else None,
        "has_transcript": r["has_transcript"],
        "awaiting":      _awaiting(r),
        "unread":        _unread(r),
    }


async def _list(status: str, page: int, limit: int, owner: int | None = None) -> dict:
    """Page de tickets ; `owner` restreint aux tickets de ce membre (paramètre lié, jamais interpolé)."""
    conditions: list[str] = []
    args: list = []
    if status != "all":
        conditions.append(f"t.status = ${len(args) + 1}")
        args.append(status)
    if owner is not None:
        conditions.append(f"t.user_id = ${len(args) + 1}")
        args.append(owner)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    rows = await db.fetch(
        f"""
        SELECT {_COLUMNS}
        FROM tickets t
        LEFT JOIN user_voice_data v ON v.user_id = t.user_id
        {where}
        ORDER BY t.created_at DESC
        LIMIT ${len(args) + 1} OFFSET ${len(args) + 2}
        """,
        *args, limit, (page - 1) * limit,
    )
    total = await db.fetchval(f"SELECT COUNT(*) FROM tickets t {where}", *args) or 0

    return {
        "tickets": [_serialize(r) for r in rows],
        "total": int(total),
        "page":  page,
        "limit": limit,
    }


@router.get("")
async def list_tickets(
    status: str = Query("all", pattern=_STATUS),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    require_permission(user, "tickets.manage")
    return await _list(status, page, limit)


@router.get("/mine")
async def my_tickets(
    status: str = Query("all", pattern=_STATUS),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    """Tickets ouverts par le membre connecté, mêmes champs que `GET /tickets`."""
    return await _list(status, page, limit, owner=int(user["sub"]))


# ── Types de tickets (panneau Discord et site) ───────────────────────────────

MAX_ENABLED_TYPES = 25  # limite d'une liste déroulante Discord


def _fields(raw) -> list[dict]:
    data = json.loads(raw) if isinstance(raw, (str, bytes)) else (raw or [])
    return [{"label": f["label"], "required": bool(f.get("required")), "long": bool(f.get("long")),
             "placeholder": f.get("placeholder")} for f in data]


def _stripped(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Ne peut pas être vide")
    return value


class TicketFieldIn(BaseModel):
    label: str = Field(min_length=1, max_length=45)
    _trim = field_validator("label")(lambda cls, v: _stripped(v))
    required: bool = False
    long: bool = False
    placeholder: str | None = Field(default=None, max_length=100)


class TicketTypeUpdate(BaseModel):
    label: str = Field(min_length=1, max_length=45)
    emoji: str = Field(default="📝", min_length=1, max_length=16)
    description: str = Field(default="", max_length=100)
    prefix: str = Field(pattern=r"^[a-z0-9-]{1,20}$")
    position: int = Field(default=0, ge=0, le=1000)
    enabled: bool = True
    fields: list[TicketFieldIn] = Field(min_length=1, max_length=5)

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        return _stripped(v)

    @field_validator("emoji")
    @classmethod
    def _emoji(cls, v: str) -> str:
        v = _stripped(v)
        # Du texte (« Support ») ferait refuser toute la liste par Discord.
        if re.fullmatch(r"[A-Za-z0-9_ ]+", v):
            raise ValueError("L'emoji doit être un emoji, pas du texte")
        return v


class TicketTypeCreate(TicketTypeUpdate):
    slug: str = Field(pattern=r"^[a-z0-9-]{1,30}$")


class OpenTicketIn(BaseModel):
    type_id: int
    answers: list[str] = Field(max_length=5)

    @field_validator("answers")
    @classmethod
    def _answers_length(cls, value: list[str]) -> list[str]:
        if any(len(a) > 1000 for a in value):
            raise ValueError("Réponse trop longue")
        return value


_TYPE_COLUMNS = "id, slug, label, emoji, description, prefix, position, enabled, fields"


@router.get("/types")
async def list_public_types(user: dict = Depends(get_current_user)):
    """Types actifs et leurs champs : de quoi construire le formulaire d'ouverture d'un ticket."""
    rows = await db.fetch(
        f"SELECT {_TYPE_COLUMNS} FROM ticket_types WHERE guild_id = $1 AND enabled = TRUE "
        "ORDER BY position, id", _guild_id())
    return {"types": [{"id": r["id"], "slug": r["slug"], "label": r["label"], "emoji": r["emoji"],
                       "description": r["description"], "fields": _fields(r["fields"])} for r in rows]}


_OPEN_ERRORS = {
    "already": (409, "Tu as déjà un ticket ouvert."),
    "unavailable": (404, "Ce type de ticket n'est plus disponible."),
    "not_member": (403, "Rejoins d'abord le serveur Discord pour ouvrir un ticket."),
    "failed": (502, "Le ticket n'a pas pu être créé, réessaie plus tard."),
}


@router.post("/open")
@limiter.limit("3/minute")
async def open_ticket(request: Request, body: OpenTicketIn, user: dict = Depends(get_current_user)):
    """Ouvre un ticket de panneau : le bot valide, applique la règle d'unicité et crée le salon."""
    result = await bot_client.bot_post(
        "/tickets/open",
        json={"user_id": int(user["sub"]), "type_id": body.type_id, "answers": body.answers},
        timeout=20,
    )
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    status = result.get("status")
    if status == "opened":
        return {"channel_id": result["channel_id"], "guild_id": result["guild_id"]}
    if status == "invalid":
        raise HTTPException(status_code=422, detail=" ".join(result.get("errors") or ["Formulaire invalide."]))
    code, detail = _OPEN_ERRORS.get(status, (502, "Réponse inattendue du bot."))
    raise HTTPException(status_code=code, detail=detail)


async def _refresh_panel() -> bool:
    result = await bot_client.bot_post("/tickets/panel/refresh", json={}, timeout=15)
    return bool(result and result.get("ok"))


@router.get("/admin/types")
async def list_admin_types(user: dict = Depends(get_current_user)):
    require_permission(user, "tickets.manage")
    rows = await db.fetch(
        f"SELECT {_TYPE_COLUMNS} FROM ticket_types WHERE guild_id = $1 ORDER BY position, id", _guild_id())
    return {"types": [{"id": r["id"], "slug": r["slug"], "label": r["label"], "emoji": r["emoji"],
                       "description": r["description"], "prefix": r["prefix"], "position": r["position"],
                       "enabled": r["enabled"], "fields": _fields(r["fields"])} for r in rows]}


async def _check_enabled_quota(guild: int, enabled: bool, own_id: int) -> None:
    if not enabled:
        return
    others = await db.fetchval(
        "SELECT COUNT(*) FROM ticket_types WHERE guild_id = $1 AND enabled = TRUE AND id <> $2", guild, own_id) or 0
    if int(others) + 1 > MAX_ENABLED_TYPES:
        raise HTTPException(status_code=422, detail=f"{MAX_ENABLED_TYPES} types actifs au maximum (liste de Discord).")


def _fields_json(fields: list[TicketFieldIn]) -> str:
    return json.dumps([f.model_dump() for f in fields], ensure_ascii=False)


@router.post("/admin/types")
async def create_type(body: TicketTypeCreate, user: dict = Depends(get_current_user)):
    require_permission(user, "tickets.manage")
    guild = _guild_id()
    panel = await db.fetchrow("SELECT id FROM ticket_panels WHERE guild_id = $1 ORDER BY id LIMIT 1", guild)
    if panel is None:
        raise HTTPException(status_code=409, detail="Aucun panneau de tickets : applique la migration 033.")
    if await db.fetchval("SELECT 1 FROM ticket_types WHERE slug = $1", body.slug):
        raise HTTPException(status_code=409, detail="Ce slug existe déjà.")
    await _check_enabled_quota(guild, body.enabled, 0)
    row = await db.fetchrow(
        "INSERT INTO ticket_types (panel_id, guild_id, slug, prefix, position, enabled, label, emoji, "
        "description, welcome_message, fields) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, '', $10::jsonb) "
        "RETURNING id",
        panel["id"], guild, body.slug, body.prefix, body.position, body.enabled, body.label, body.emoji,
        body.description, _fields_json(body.fields),
    )
    await _log("ticket_type_create", int(user["sub"]), target_name=body.label,
               details={"type": body.label, "slug": body.slug})
    return {"id": row["id"], "panel_refreshed": await _refresh_panel()}


@router.put("/admin/types/{type_id}")
async def update_type(type_id: int, body: TicketTypeUpdate, user: dict = Depends(get_current_user)):
    require_permission(user, "tickets.manage")
    guild = _guild_id()
    await _check_enabled_quota(guild, body.enabled, type_id)
    before = await db.fetchrow(
        f"SELECT prefix, position, enabled, label, emoji, description, fields FROM ticket_types "
        "WHERE id = $1 AND guild_id = $2", type_id, guild)
    row = await db.fetchrow(
        "UPDATE ticket_types SET prefix = $3, position = $4, enabled = $5, label = $6, emoji = $7, "
        "description = $8, fields = $9::jsonb WHERE id = $1 AND guild_id = $2 RETURNING id",
        type_id, guild, body.prefix, body.position, body.enabled, body.label, body.emoji,
        body.description, _fields_json(body.fields),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Type introuvable")
    if before is not None:
        names = ("prefix", "position", "enabled", "label", "emoji", "description")
        old = {**{k: before[k] for k in names}, "fields": _fields(before["fields"])}
        new = {**body.model_dump(include=set(names)), "fields": _fields(json.loads(_fields_json(body.fields)))}
        details = journal.changes(old, new)
        if details:
            await _log("ticket_type_update", int(user["sub"]), details=details, target_name=body.label)
    return {"id": row["id"], "panel_refreshed": await _refresh_panel()}


@router.delete("/admin/types/{type_id}")
async def delete_type(type_id: int, user: dict = Depends(get_current_user)):
    require_permission(user, "tickets.manage")
    if await db.fetchval("SELECT 1 FROM tickets WHERE type_id = $1 LIMIT 1", type_id):
        raise HTTPException(status_code=409, detail="Des tickets utilisent ce type : désactive-le plutôt.")
    ticket_type = await db.fetchrow("SELECT label FROM ticket_types WHERE id = $1 AND guild_id = $2",
                                    type_id, _guild_id())
    row = await db.fetchrow("DELETE FROM ticket_types WHERE id = $1 AND guild_id = $2 RETURNING id",
                            type_id, _guild_id())
    if row is None:
        raise HTTPException(status_code=404, detail="Type introuvable")
    label = ticket_type["label"] if ticket_type else None
    await _log("ticket_type_delete", int(user["sub"]), details={"type": label}, target_name=label)
    return {"id": row["id"], "panel_refreshed": await _refresh_panel()}


@router.post("/admin/panel/refresh")
async def refresh_panel(user: dict = Depends(get_current_user)):
    require_permission(user, "tickets.manage")
    result = await bot_client.bot_post("/tickets/panel/refresh", json={}, timeout=15)
    if result is None:
        exc = HTTPException(status_code=502, detail="Le bot est injoignable")
        await _log_failure("ticket_panel_refresh", int(user["sub"]), exc)
        raise exc
    await _log("ticket_panel_refresh", int(user["sub"]), details={"panneau mis à jour": bool(result.get("ok"))})
    return {"panel_refreshed": bool(result.get("ok"))}


# ── Discussion d'un ticket depuis le site ────────────────────────────────────

class TicketMessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=1000)

    @field_validator("content")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        return _stripped(v)


async def _ticket_for(ticket_id: int, user: dict):
    """Ticket lisible par l'utilisateur : le sien, ou n'importe lequel avec ``tickets.manage``.

    Un ticket d'autrui répond 403 (jamais 404), comme pour la transcription.
    """
    row = await db.fetchrow(
        "SELECT user_id, channel_id, status, ticket_number, subject, last_author_is_owner, "
        "last_staff_message_id, owner_read_message_id FROM tickets WHERE id = $1", ticket_id)
    if not (row is not None and str(row["user_id"]) == str(user.get("sub"))):
        require_permission(user, "tickets.manage")
    if row is None:
        raise HTTPException(status_code=404, detail="Ticket introuvable")
    return row


def _is_image(data: bytes) -> bool:
    return (data.startswith(bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A]))
            or data.startswith(bytes([0xFF, 0xD8, 0xFF]))
            or data.startswith((b"GIF87a", b"GIF89a"))
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))


async def _post_to_bot(row, user: dict, content: str, image_b64: str | None) -> dict:
    me = await db.fetchrow(
        "SELECT COALESCE(nickname, username) AS name, discord_avatar FROM user_voice_data WHERE user_id = $1",
        int(user["sub"]))
    avatar = me["discord_avatar"] if me and str(me["discord_avatar"] or "").startswith("https://") else None
    payload = {"author_id": int(user["sub"]),
               "author_name": (me["name"] if me and me["name"] else str(user["sub"]))[:80],
               "avatar_url": avatar, "content": content}
    if image_b64:
        payload["image_b64"] = image_b64
    result = await bot_client.bot_post(f"/tickets/channel/{row['channel_id']}/messages", json=payload,
                                       timeout=20 if image_b64 else 10)
    if result is None:
        raise HTTPException(status_code=502, detail="Le message n'a pas pu être envoyé, réessaie.")
    return {"id": result.get("id")}


async def _log_staff_reply(row, user: dict, details: dict, exc: Exception | None = None) -> None:
    """Une ligne quand le staff écrit dans le ticket d'un membre (jamais le texte) ; échec si ``exc``."""
    if str(row["user_id"]) != str(user.get("sub")):
        if exc is None:
            await _log("ticket_staff_reply", int(user["sub"]), int(row["user_id"]), details)
        else:
            await _log_failure("ticket_staff_reply", int(user["sub"]), exc, int(row["user_id"]), details)


async def _post_to_bot_logged(row, user: dict, content: str, image_b64: str | None, details: dict) -> dict:
    try:
        result = await _post_to_bot(row, user, content, image_b64)
    except Exception as exc:
        await _log_staff_reply(row, user, details, exc)
        raise
    await _log_staff_reply(row, user, details)
    return result


@router.get("/{ticket_id}/messages")
async def ticket_messages(ticket_id: int, after: str | None = Query(default=None, pattern=r"^\d{1,25}$"),
                          user: dict = Depends(get_current_user)):
    row = await _ticket_for(ticket_id, user)
    path = f"/tickets/channel/{row['channel_id']}/messages" + (f"?after={after}" if after else "")
    result = await bot_client.bot_get(path, timeout=10)
    if result is None:
        if row["status"] == "open":
            raise HTTPException(status_code=502, detail="Le bot est injoignable")
        result = {"messages": []}  # ticket fermé dont le salon a été purgé : la page dit « fermé »
    me = str(user.get("sub"))
    if str(row["user_id"]) == me:
        # Ouvrir la discussion vaut lecture : indicateur « nouvelle réponse » et cloche remis à zéro.
        await db.execute(
            "UPDATE tickets SET owner_read_message_id = last_staff_message_id WHERE id = $1 "
            "AND last_staff_message_id IS NOT NULL AND owner_read_message_id IS DISTINCT FROM last_staff_message_id",
            ticket_id)
        await db.execute(
            "UPDATE user_notifications SET read = TRUE WHERE user_id = $1 AND related_id = $2 "
            "AND type = 'ticket_reply' AND read = FALSE", int(me), ticket_id)
    return {
        "ticket": {"id": ticket_id, "ticket_number": row["ticket_number"], "subject": row["subject"],
                   "status": row["status"], "awaiting": _awaiting(row)},
        "messages": [{**m, "mine": m.get("author_id") == me} for m in result.get("messages", [])],
    }


@router.post("/{ticket_id}/messages")
@limiter.limit("20/minute")
async def send_ticket_message(request: Request, ticket_id: int, body: TicketMessageIn,
                              user: dict = Depends(get_current_user)):
    row = await _ticket_for(ticket_id, user)
    if row["status"] != "open":
        raise HTTPException(status_code=409, detail="Ce ticket est fermé.")
    return await _post_to_bot_logged(row, user, body.content, None, {"longueur": len(body.content)})


IMAGE_MAX = 5 * 1024 * 1024


@router.post("/{ticket_id}/messages/image")
@limiter.limit("10/minute")
async def send_ticket_image(request: Request, ticket_id: int, user: dict = Depends(get_current_user)):
    """Image (PNG, JPEG, GIF, WebP, 5 Mo au plus) avec légende facultative : type vérifié sur les octets."""
    row = await _ticket_for(ticket_id, user)
    if row["status"] != "open":
        raise HTTPException(status_code=409, detail="Ce ticket est fermé.")
    form = await _capped_form(request)
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile) or not file.filename:
            raise HTTPException(status_code=422, detail="Image manquante")
        caption = form.get("content") or ""
        if not isinstance(caption, str) or len(caption) > 1000:
            raise HTTPException(status_code=422, detail="Légende trop longue (1000 caractères au plus).")
        chunks, size = [], 0
        while chunk := await file.read(64 * 1024):
            size += len(chunk)
            if size > IMAGE_MAX:
                raise _too_large()
            chunks.append(chunk)
        data = b"".join(chunks)
    finally:
        await form.close()
    if not _is_image(data):
        raise HTTPException(status_code=400, detail="Seules les images PNG, JPEG, GIF et WebP sont acceptées.")
    return await _post_to_bot_logged(row, user, caption.strip(), base64.b64encode(data).decode(), {"image": True})


_CLOSE_REFUSALS = {
    "not_open": "Ce ticket est déjà fermé ou en cours de fermeture.",
    "ad_pending": "La publicité de ce ticket attend la décision du staff : « Publier » ou « Refuser » d’abord.",
}


async def _close_by_bot(row, user: dict) -> None:
    me = await db.fetchrow(
        "SELECT COALESCE(nickname, username) AS name FROM user_voice_data WHERE user_id = $1", int(user["sub"]))
    name = me["name"] if me and me["name"] else str(user["sub"])
    # La transcription relit jusqu'à 500 messages : le délai est large.
    result = await bot_client.bot_post(f"/tickets/channel/{row['channel_id']}/close",
                                       json={"author_id": int(user["sub"]), "author_name": name[:80]}, timeout=60)
    status = result.get("status") if result else None
    if status in _CLOSE_REFUSALS:
        raise HTTPException(status_code=409, detail=_CLOSE_REFUSALS[status])
    if status != "closed":
        raise HTTPException(status_code=502, detail="La fermeture a échoué, réessaie.")


@router.post("/{ticket_id}/close")
@limiter.limit("5/minute")
async def close_ticket(request: Request, ticket_id: int, user: dict = Depends(get_current_user)):
    """Ferme le ticket (le sien, ou n'importe lequel avec ``tickets.manage``) : le bot fait le travail."""
    row = await _ticket_for(ticket_id, user)
    if row["status"] != "open":
        raise HTTPException(status_code=409, detail=_CLOSE_REFUSALS["not_open"])
    staff = str(row["user_id"]) != str(user.get("sub"))
    details = {"ticket": row["ticket_number"]}
    try:
        await _close_by_bot(row, user)
    except Exception as exc:
        if staff:
            await _log_failure("ticket_staff_close", int(user["sub"]), exc, int(row["user_id"]), details)
        raise
    if staff:
        await _log("ticket_staff_close", int(user["sub"]), int(row["user_id"]), details)
    return {"ok": True}


@router.get("/{ticket_id}/transcript", response_class=HTMLResponse)
async def get_transcript(
    ticket_id: int,
    user: dict = Depends(get_current_user),
):
    row = await db.fetchrow(
        "SELECT user_id, transcript_html FROM tickets WHERE id = $1", ticket_id
    )
    # Droit « tickets.manage » : tout ticket. Membre : le sien seulement. Un ticket d'autrui
    # répond 403 (jamais 404 pour un autre membre qui le demande), pour ne pas révéler quels
    # identifiants existent.
    is_owner = row is not None and str(row["user_id"]) == str(user.get("sub"))
    if not is_owner:
        require_permission(user, "tickets.manage")
    if not row:
        raise HTTPException(status_code=404, detail="Ticket introuvable")
    if not row["transcript_html"]:
        raise HTTPException(status_code=404, detail="Aucun transcript pour ce ticket")

    # Servie sur l'origine du site (via le proxy) : isolée par une CSP « sandbox », qui couvre
    # aussi les transcriptions déjà en base, générées avant l'échappement complet du bot.
    return HTMLResponse(content=row["transcript_html"], headers=TRANSCRIPT_HEADERS)
