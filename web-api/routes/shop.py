"""Boutique WafiPiece : le site lit la base, le bot seul débite et crédite."""
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field, model_validator

import bot_client
import database as db
import journal
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_permission
from routes.admin import _log, _log_failure

router = APIRouter(prefix="/shop", tags=["shop"])
DAILY_CAP = 60  # même valeur que le bot (`utils/shop.py`)

_REFUSALS = {
    "funds": (409, "Tu n'as pas assez de WafiPièces."),
    "owned": (409, "Tu as déjà cet article."),
    "unavailable": (404, "Cet article n'est plus en vente."),
    "not_member": (403, "Rejoins d'abord le serveur Discord."),
    "role_unavailable": (409, "Ce rôle n'est pas disponible pour le moment."),
    "failed": (502, "Discord a refusé : tu as été remboursé."),
    "muted": (403, "Impossible tant que tu es mute."),
    "banned": (403, "La location de salon t'est interdite."),
    "full": (409, "Tous les salons sont loués pour le moment."),
    "no_category": (409, "La location de salons n'est pas encore ouverte."),
}


def _iso(value):
    return value.isoformat() if value else None


@router.get("")
async def overview(user: dict = Depends(get_current_user)):
    me = int(user["sub"])
    wallet = await db.fetchrow("SELECT balance, infinite FROM wallets WHERE user_id = $1", me)
    items = await db.fetch(
        "SELECT id, kind, name, description, price, duration_days FROM shop_items WHERE enabled ORDER BY price, id")
    purchases = await db.fetch(
        "SELECT id, item_id, kind, name, price, status, expires_at, created_at FROM shop_purchases "
        "WHERE user_id = $1 ORDER BY created_at DESC LIMIT 20", me)
    history = await db.fetch(
        "SELECT id, delta, reason, created_at FROM wafi_ledger WHERE user_id = $1 ORDER BY id DESC LIMIT 20", me)
    return {
        "balance": wallet["balance"] if wallet else 0,
        "infinite": bool(wallet and wallet["infinite"]),
        "daily_cap": DAILY_CAP,
        "items": [dict(i) for i in items],
        "purchases": [{**dict(p), "expires_at": _iso(p["expires_at"]), "created_at": _iso(p["created_at"])}
                      for p in purchases],
        "history": [{**dict(h), "created_at": _iso(h["created_at"])} for h in history],
    }


class BuyIn(BaseModel):
    item_id: int = Field(ge=1, le=2_147_483_647)


@router.post("/buy")
@limiter.limit("10/minute")
async def buy(request: Request, body: BuyIn, user: dict = Depends(get_current_user)):
    result = await bot_client.bot_post("/shop/buy", json={"user_id": int(user["sub"]), "item_id": body.item_id},
                                       timeout=15)
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable : vérifie ton solde avant de réessayer.")
    if result.get("status") != "bought":
        code, detail = _REFUSALS.get(result.get("status"), (502, "Réponse inattendue du bot."))
        raise HTTPException(status_code=code, detail=detail)
    return {"balance": result["balance"]}


_STAKE_REFUSALS = {
    "closed": (409, "Les participations sont closes."),
    "funds": (409, "Tu n'as pas assez de WafiPièces (le solde infini ne compte pas ici)."),
    "creator": (403, "Tu as créé ce pari : tu ne peux pas y miser."),
    "other_choice": (409, "Tu as déjà misé sur un autre choix."),
    "max": (409, "Tu dépasses le maximum par membre."),
    "invalid": (422, "Quantité invalide."),
    "not_member": (403, "Rejoins d'abord le serveur Discord."),
}


@router.get("/events")
async def events(user: dict = Depends(get_current_user)):
    """Le bot filtre : lui seul sait quels salons le membre voit."""
    result = await bot_client.bot_get(f"/shop/events?user_id={int(user['sub'])}", timeout=8)
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    return {"events": result["events"]}


class StakeIn(BaseModel):
    choice: int = Field(default=0, ge=0, le=3)
    qty: int = Field(ge=1, le=100)


@router.post("/events/{event_id}/stake")
@limiter.limit("10/minute")
async def stake(request: Request, body: StakeIn, event_id: int = Path(ge=1, le=2_147_483_647),
                user: dict = Depends(get_current_user)):
    result = await bot_client.bot_post(f"/shop/events/{event_id}/stake", json={
        "user_id": int(user["sub"]), "choice": body.choice, "qty": body.qty}, timeout=15)
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable : vérifie ton solde avant de réessayer.")
    if result.get("status") != "ok":
        code, detail = _STAKE_REFUSALS.get(result.get("status"), (502, "Réponse inattendue du bot."))
        raise HTTPException(status_code=code, detail=detail)
    return {"balance": result["balance"]}


@router.get("/titles/{user_id}")
async def title(user_id: int = Path(ge=1, le=9_223_372_036_854_775_807)):
    """Titre de profil porté : le dernier acheté et encore actif."""
    value = await db.fetchval(
        "SELECT name FROM shop_purchases WHERE user_id = $1 AND kind = 'title' AND status = 'active' "
        "AND (expires_at IS NULL OR expires_at > NOW()) ORDER BY id DESC LIMIT 1", user_id)
    return {"title": value}


# ── Administration ───────────────────────────────────────────────────────────

class ItemIn(BaseModel):
    kind: Literal["role", "title", "streak_shield", "xp_boost", "voice_room"]
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)
    price: int = Field(ge=1, le=1_000_000)
    role_id: str | None = Field(default=None, pattern=r"^\d{1,19}$")
    duration_days: int | None = Field(default=None, ge=1, le=3650)
    enabled: bool = True

    @model_validator(mode="after")
    def coherent(self):
        if (self.kind == "role") != (self.role_id is not None):
            raise ValueError("Un rôle est requis pour un article de type rôle, et lui seul.")
        if self.kind == "xp_boost" and self.duration_days is None:
            raise ValueError("Un boost d'XP a une durée.")
        if self.kind == "streak_shield":
            self.duration_days = None  # consommé à l'usage, pas à la date
        if self.kind == "voice_room":
            self.duration_days = 7  # le prix est à la semaine
        return self


async def _check_role(item: ItemIn) -> int | None:
    if item.kind != "role":
        return None
    result = await bot_client.bot_get(f"/shop/roles/{int(item.role_id)}/check", timeout=5)
    if result is None:
        raise HTTPException(status_code=502, detail="Le bot est injoignable")
    if result.get("problem"):
        raise HTTPException(status_code=422, detail=result["problem"])
    return int(item.role_id)


async def _single_voice_room(item: ItemIn, item_id: int = 0) -> None:
    if item.kind == "voice_room" and await db.fetchval(
            "SELECT id FROM shop_items WHERE kind = 'voice_room' AND id <> $1", item_id):
        raise HTTPException(status_code=409, detail="La boutique a déjà un article de salon vocal.")


def _values(item: ItemIn, role_id: int | None) -> tuple:
    return (item.kind, item.name, item.description, item.price, role_id, item.duration_days, item.enabled)


@router.get("/admin/items")
async def admin_items(user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    rows = await db.fetch(
        "SELECT id, kind, name, description, price, role_id, duration_days, enabled FROM shop_items ORDER BY id")
    return {"items": [{**dict(r), "role_id": str(r["role_id"]) if r["role_id"] else None} for r in rows]}


@router.post("/admin/items")
async def create_item(body: ItemIn, user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    await _single_voice_room(body)
    row = await db.fetchrow(
        "INSERT INTO shop_items (kind, name, description, price, role_id, duration_days, enabled) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id", *_values(body, await _check_role(body)))
    await _log("shop_item_create", int(user["sub"]), target_name=body.name,
               details={"article": body.name, "type": body.kind, "prix": body.price})
    return {"id": row["id"]}


@router.put("/admin/items/{item_id}")
async def update_item(item_id: int, body: ItemIn, user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    await _single_voice_room(body, item_id)
    before = await db.fetchrow(
        "SELECT kind, name, description, price, role_id, duration_days, enabled FROM shop_items WHERE id = $1",
        item_id)
    role_id = await _check_role(body)
    row = await db.fetchrow(
        "UPDATE shop_items SET kind = $1, name = $2, description = $3, price = $4, role_id = $5, "
        "duration_days = $6, enabled = $7 WHERE id = $8 RETURNING id",
        *_values(body, role_id), item_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article introuvable")
    if before is not None:
        names = ("kind", "name", "description", "price", "role_id", "duration_days", "enabled")
        after = dict(zip(names, _values(body, role_id)))
        details = journal.changes({k: before[k] for k in names}, after)
        if details:
            await _log("shop_item_update", int(user["sub"]), details=details, target_name=body.name)
    return {"id": row["id"]}


@router.delete("/admin/items/{item_id}")
async def delete_item(item_id: int, user: dict = Depends(get_current_user)):
    """Les achats déjà faits restent (et expirent normalement)."""
    require_permission(user, "settings.manage")
    item = await db.fetchrow("SELECT name FROM shop_items WHERE id = $1", item_id)
    try:
        row = await db.fetchrow("DELETE FROM shop_items WHERE id = $1 RETURNING id", item_id)
    except asyncpg.RestrictViolationError:  # déclencheur `shop_items_open_raffle`
        raise HTTPException(status_code=409, detail="Cet article est le lot d'une tombola ouverte : "
                            "attends le tirage ou annule la tombola avant de le supprimer.")
    if row is None:
        raise HTTPException(status_code=404, detail="Article introuvable")
    name = item["name"] if item else None
    await _log("shop_item_delete", int(user["sub"]), details={"article": name}, target_name=name)
    return {"id": row["id"]}


class PiecesIn(BaseModel):
    user_id: str = Field(pattern=r"^\d{1,19}$")
    amount: int = Field(ge=-100_000, le=100_000)
    reason: str = Field(min_length=1, max_length=200, pattern=r"\S")


@router.post("/admin/pieces")
async def pieces(body: PiecesIn, user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    if body.amount == 0:
        raise HTTPException(status_code=422, detail="Montant nul")
    actor = await db.fetchval("SELECT COALESCE(nickname, username) FROM user_voice_data WHERE user_id = $1",
                              int(user["sub"]))
    result = await bot_client.bot_post("/shop/pieces", json={
        "user_id": int(body.user_id), "amount": body.amount, "reason": body.reason.strip(),
        "actor": str(actor or user["sub"])[:100]}, timeout=10)
    details = {"montant": body.amount, "motif": body.reason.strip()}
    if result is None:
        exc = HTTPException(status_code=502, detail="Le bot est injoignable : vérifie le solde avant de réessayer.")
        await _log_failure("wafi_adjust", int(user["sub"]), exc, int(body.user_id), details)
        raise exc
    await _log("wafi_adjust", int(user["sub"]), int(body.user_id), details)
    return {"applied": result["applied"], "balance": result["balance"]}


# ── Salon des publicités ─────────────────────────────────────────────────────

class AdChannelsIn(BaseModel):
    channel_id: str | None = Field(default=None, pattern=r"^[1-9]\d{0,18}$")


@router.get("/admin/ads")
async def ad_channels(user: dict = Depends(get_current_user)):
    require_permission(user, "settings.manage")
    row = await db.fetchrow("SELECT channel_id FROM ad_config")
    return {"channel_id": str(row["channel_id"]) if row and row["channel_id"] else None}


@router.put("/admin/ads")
async def set_ad_channels(body: AdChannelsIn, user: dict = Depends(get_current_user)):
    """Le bot vérifie le salon et ses droits avant d'enregistrer."""
    require_permission(user, "settings.manage")
    actor_id = int(user["sub"])
    payload = {"channel_id": int(body.channel_id) if body.channel_id else None}
    old = await db.fetchrow("SELECT channel_id FROM ad_config")
    result = await bot_client.bot_post("/ads/channels", json=payload, timeout=15)
    exc = None
    if result is None:
        exc = HTTPException(status_code=502, detail="Le bot est injoignable : rien n'a été changé.")
    elif not result.get("ok"):
        exc = HTTPException(status_code=409, detail=result.get("problem") or "Salon refusé.")
    if exc is not None:
        await _log_failure("ads_channel_update", actor_id, exc)
        raise exc
    before = str(old["channel_id"]) if old and old["channel_id"] else None
    details = journal.changes({"salon des publicités": before}, {"salon des publicités": body.channel_id or None})
    if details:
        await _log("ads_channel_update", actor_id, details=details)
    return {"ok": True}
