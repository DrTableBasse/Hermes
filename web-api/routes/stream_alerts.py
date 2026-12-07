"""Alertes Twitch et YouTube et leurs clés : administrateurs seulement, tout est relayé au bot qui valide et écrit."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import bot_client
from middleware.auth_middleware import get_current_user

router = APIRouter(tags=["stream-alerts"])

REFUSALS = {
    "invalid": (422, "Clé mal recopiée"),
    "refused": (422, "La plateforme refuse cette clé : vérifie la saisie"),
    "unreachable": (502, "La plateforme ne répond pas : rien n'a été enregistré, réessaie"),
    "bad_channel": (422, "Hermes ne peut pas écrire dans ce salon"),
    "bad_role": (422, "Ce rôle ne peut pas être mentionné par une alerte"),
    "no_keys": (409, "Enregistre d'abord les clés Twitch"),
    "not_found": (422, "Chaîne introuvable"),
    "handle_needs_key": (422, "Un @pseudo demande la clé YouTube : colle sinon l'adresse youtube.com/channel/UC…"),
    "duplicate": (409, "Cette chaîne est déjà suivie dans ce salon"),
}


def _admins_only(user: Optional[dict]) -> None:
    """Propriétaire ou rôle administration : aucun droit du site ne suffit.

    ``auth_middleware.require_admin`` n'est pas utilisé : c'est un alias du droit ``admin.view``, attribuable.
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Non authentifié")
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")


class TwitchKeys(BaseModel):
    client_id: str
    client_secret: str


class YoutubeKey(BaseModel):
    api_key: str


class Alert(BaseModel):
    platform: Literal["twitch", "youtube"]
    channel: str = Field(min_length=1, max_length=200)
    discord_channel_id: str = Field(pattern=r"^\d{1,20}$")
    role_id: Optional[str] = Field(default=None, pattern=r"^\d{1,20}$")


async def _relay(path: str, payload: Optional[dict] = None) -> dict:
    result = await bot_client.bot_post(path, json=payload, timeout=25)
    if result is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    if result.get("status") != "ok":
        code, detail = REFUSALS.get(result.get("status"), (502, "Action impossible"))
        raise HTTPException(status_code=code, detail=detail)
    return result


@router.get("/admin/stream-alerts")
async def overview(user: dict = Depends(get_current_user)):
    _admins_only(user)
    data = await bot_client.bot_get("/live-alerts")
    if data is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    return data


@router.post("/admin/stream-alerts")
async def add(body: Alert, user: dict = Depends(get_current_user)):
    _admins_only(user)
    result = await _relay("/live-alerts", {
        "platform": body.platform, "channel": body.channel,
        "discord_channel_id": int(body.discord_channel_id),
        "role_id": int(body.role_id) if body.role_id else None, "actor_id": int(user["sub"])})
    return {"id": result["id"], "name": result["name"]}


@router.delete("/admin/stream-alerts/{alert_id}")
async def remove(alert_id: int, user: dict = Depends(get_current_user)):
    _admins_only(user)
    result = await bot_client.bot_post(f"/live-alerts/{alert_id}/remove")
    if result is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    if result.get("status") != "ok":
        raise HTTPException(status_code=404, detail="Alerte introuvable")
    return {"ok": True}


@router.put("/admin/integrations/twitch")
async def put_twitch(body: TwitchKeys, user: dict = Depends(get_current_user)):
    """Le secret ne fait que passer : le bot le vérifie, le chiffre et le garde."""
    _admins_only(user)
    await _relay("/integrations/twitch", {
        "client_id": body.client_id, "client_secret": body.client_secret, "actor_id": int(user["sub"])})
    return {"ok": True}


@router.delete("/admin/integrations/twitch")
async def delete_twitch(user: dict = Depends(get_current_user)):
    _admins_only(user)
    await _relay("/integrations/twitch/clear")
    return {"ok": True}


@router.put("/admin/integrations/youtube")
async def put_youtube(body: YoutubeKey, user: dict = Depends(get_current_user)):
    _admins_only(user)
    await _relay("/integrations/youtube", {"api_key": body.api_key, "actor_id": int(user["sub"])})
    return {"ok": True}


@router.delete("/admin/integrations/youtube")
async def delete_youtube(user: dict = Depends(get_current_user)):
    _admins_only(user)
    await _relay("/integrations/youtube/clear")
    return {"ok": True}
