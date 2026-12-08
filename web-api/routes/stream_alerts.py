"""Streamers (fiches d'alerte Twitch et YouTube) : droit ``streamers.manage`` ; clés des plateformes : administrateurs
seulement. Tout est relayé au bot, qui valide et écrit."""
from typing import Literal, Optional

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import bot_client
from actor_rank import actor_rank, outranks
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_permission
from routes import admin

router = APIRouter(tags=["stream-alerts"])

REFUSALS = {
    "invalid": (422, "Clé mal recopiée"),
    "refused": (422, "La plateforme refuse cette clé : vérifie la saisie"),
    # 424 et non 5xx : le bot va bien, le site ne doit pas dire qu'il s'est viandé.
    "unreachable": (424, "La plateforme ne répond pas : rien n'a été enregistré, réessaie"),
    "bad_channel": (422, "Hermes ne peut pas écrire dans ce salon"),
    "bad_role": (422, "Ce rôle ne peut pas être mentionné par une alerte"),
    "no_keys": (409, "Enregistre d'abord les clés Twitch"),
    "not_found": (422, "Chaîne introuvable"),
    "handle_needs_key": (422, "Un @pseudo demande la clé YouTube : colle sinon l'adresse youtube.com/channel/UC…"),
    "duplicate": (409, "Cette chaîne est déjà suivie dans ce salon"),
    "bad_message": (422, "Message trop long (1000 caractères au plus)"),
}
MAX_MESSAGE = 1000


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
    message: Optional[str] = Field(default=None, max_length=MAX_MESSAGE)


class AlertUpdate(BaseModel):
    """Corps complet : la fiche est réécrite telle quelle (rôle ``None`` : aucun ; message ``None`` ou vide : défaut)."""
    discord_channel_id: str = Field(pattern=r"^\d{1,20}$")
    role_id: Optional[str] = Field(pattern=r"^\d{1,20}$")
    message: Optional[str] = Field(max_length=MAX_MESSAGE)
    enabled: bool


async def _check_role(user: dict, role_id: Optional[str], alert_id: Optional[int] = None) -> None:
    """Un administrateur choisit tout rôle (le bot refuse @everyone et les rôles administrateurs) ; sinon, seulement
    un rôle strictement sous son rôle le plus haut : pas de ping d'un rôle large au-dessus de lui.

    En modification, le rôle déjà en place (posé par un administrateur) est gardé sans contrôle : mettre en pause ou
    corriger le message d'une telle fiche reste possible."""
    if not role_id or user.get("is_admin"):
        return
    if alert_id is not None:
        data = await bot_client.bot_get("/live-alerts", timeout=5)
        if data is None:
            raise HTTPException(status_code=502, detail="Bot injoignable")
        current = next((a for a in data.get("alerts", []) if a["id"] == alert_id), None)
        if current is not None and current.get("role_id") == role_id:
            return
    roles = (await admin._bot("get", "/discord/roles"))["roles"]
    role = next((r for r in roles if r["id"] == role_id), None)
    if role is None:
        raise HTTPException(status_code=422, detail="Ce rôle ne peut pas être mentionné par une alerte")
    if not outranks(await actor_rank(user), int(role["position"])):
        raise HTTPException(status_code=403, detail="Ce rôle est au niveau du vôtre ou au-dessus : choisis-en un plus bas")


async def _relay(path: str, payload: Optional[dict] = None) -> dict:
    result = await bot_client.bot_post(path, json=payload, timeout=25)
    if result is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    if result.get("status") != "ok":
        code, detail = REFUSALS.get(result.get("status"), (502, "Action impossible"))
        raise HTTPException(status_code=code, detail=detail)
    return result


async def _relay_keys(action: str, actor_id: int, path: str, payload: Optional[dict] = None) -> None:
    """Relaie au bot et journalise sans jamais écrire de valeur de clé (``details`` vide ; l'erreur est un texte fixe)."""
    try:
        await _relay(path, payload)
    except HTTPException as exc:
        await admin._log_failure(action, actor_id, exc)
        raise
    await admin._log(action, actor_id)


@router.get("/admin/stream-alerts")
async def overview(user: dict = Depends(get_current_user)):
    require_permission(user, "streamers.manage")
    data = await bot_client.bot_get("/live-alerts", timeout=5)
    if data is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    if not user.get("is_admin"):  # l'identifiant client ne sert qu'au formulaire des clés, réservé aux administrateurs
        data = {**data, "twitch": {**data["twitch"], "client_id": None}}
    return data


@router.get("/admin/stream-alerts/twitch-search")
@limiter.limit("30/minute")
async def twitch_search(request: Request, q: str = Query(min_length=2, max_length=100),
                        user: dict = Depends(get_current_user)):
    require_permission(user, "streamers.manage")
    data = await bot_client.bot_get(f"/live-alerts/twitch-search?q={quote(q, safe='')}", timeout=12)
    status = data.get("status") if data else None
    if status != "ok":
        code, detail = REFUSALS.get(status, (502, "La recherche n'a pas répondu"))
        raise HTTPException(status_code=code, detail=detail)
    return {"results": data["results"]}


@router.post("/admin/stream-alerts")
async def add(body: Alert, user: dict = Depends(get_current_user)):
    require_permission(user, "streamers.manage")
    await _check_role(user, body.role_id)
    result = await _relay("/live-alerts", {
        "platform": body.platform, "channel": body.channel,
        "discord_channel_id": int(body.discord_channel_id),
        "role_id": int(body.role_id) if body.role_id else None, "message": body.message,
        "actor_id": int(user["sub"])})
    await admin._log("stream_alert_create", int(user["sub"]), None,
                     {"platform": body.platform, "channel_id": body.discord_channel_id, "role_id": body.role_id},
                     target_name=result["name"])
    return {"id": result["id"], "name": result["name"]}


@router.patch("/admin/stream-alerts/{alert_id}")
async def update(alert_id: int, body: AlertUpdate, user: dict = Depends(get_current_user)):
    require_permission(user, "streamers.manage")
    await _check_role(user, body.role_id, alert_id)
    result = await bot_client.bot_post(f"/live-alerts/{alert_id}/update", json={
        "discord_channel_id": int(body.discord_channel_id),
        "role_id": int(body.role_id) if body.role_id else None, "message": body.message,
        "enabled": body.enabled, "actor_id": int(user["sub"])}, timeout=10)
    if result is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    if result.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Fiche introuvable")
    if result.get("status") != "ok":
        code, detail = REFUSALS.get(result.get("status"), (502, "Action impossible"))
        raise HTTPException(status_code=code, detail=detail)
    await admin._log("stream_alert_update", int(user["sub"]), None,
                     {"id": alert_id, "channel_id": body.discord_channel_id, "role_id": body.role_id,
                      "enabled": body.enabled, "message_set": bool((body.message or "").strip())},
                     target_name=f"fiche {alert_id}")
    return {"ok": True}


@router.delete("/admin/stream-alerts/{alert_id}")
async def remove(alert_id: int, user: dict = Depends(get_current_user)):
    require_permission(user, "streamers.manage")
    result = await bot_client.bot_post(f"/live-alerts/{alert_id}/remove")
    if result is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    if result.get("status") != "ok":
        raise HTTPException(status_code=404, detail="Fiche introuvable")
    await admin._log("stream_alert_delete", int(user["sub"]), None, {"id": alert_id}, target_name=f"fiche {alert_id}")
    return {"ok": True}


@router.put("/admin/integrations/twitch")
async def put_twitch(body: TwitchKeys, user: dict = Depends(get_current_user)):
    """Le secret ne fait que passer : le bot le vérifie, le chiffre et le garde."""
    _admins_only(user)
    await _relay_keys("twitch_keys_set", int(user["sub"]), "/integrations/twitch", {
        "client_id": body.client_id, "client_secret": body.client_secret, "actor_id": int(user["sub"])})
    return {"ok": True}


@router.delete("/admin/integrations/twitch")
async def delete_twitch(user: dict = Depends(get_current_user)):
    _admins_only(user)
    await _relay_keys("twitch_keys_clear", int(user["sub"]), "/integrations/twitch/clear")
    return {"ok": True}


@router.put("/admin/integrations/youtube")
async def put_youtube(body: YoutubeKey, user: dict = Depends(get_current_user)):
    _admins_only(user)
    await _relay_keys("youtube_key_set", int(user["sub"]), "/integrations/youtube",
                      {"api_key": body.api_key, "actor_id": int(user["sub"])})
    return {"ok": True}


@router.delete("/admin/integrations/youtube")
async def delete_youtube(user: dict = Depends(get_current_user)):
    _admins_only(user)
    await _relay_keys("youtube_key_clear", int(user["sub"]), "/integrations/youtube/clear")
    return {"ok": True}
