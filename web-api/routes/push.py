"""Notifications push : configuration publique, préférences et abonnements du membre connecté.

Rien n'est envoyé sans abonnement explicite. La clé publique VAPID est servie à l'exécution ;
la clé privée ne quitte jamais l'environnement du serveur.
"""
import os
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints

import database as db
from bot_client import bot_get
from limiter import limiter
from middleware.auth_middleware import get_current_user
from push_policy import endpoint_allowed

router = APIRouter(prefix="/push", tags=["push"])

MAX_DEVICES = 10
GameKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,32}$")]


def push_enabled() -> bool:
    return bool(os.getenv("VAPID_PUBLIC_KEY") and os.getenv("VAPID_PRIVATE_KEY"))


class Preferences(BaseModel):
    lfg: bool
    lfg_games: list[GameKey] = Field(max_length=50)
    bell: bool
    alerts: bool


class SubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=256)
    auth: str = Field(min_length=1, max_length=128)


class Subscription(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)
    keys: SubscriptionKeys


class Unsubscribe(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)


@router.get("/config")
async def push_config():
    """Clé publique VAPID et disponibilité : sans clés serveur, le site ne propose rien."""
    enabled = push_enabled()
    return {"enabled": enabled, "public_key": os.getenv("VAPID_PUBLIC_KEY") if enabled else None}


@router.get("/preferences")
async def get_preferences(user: dict = Depends(get_current_user)):
    uid = int(user["sub"])
    row = await db.fetchrow("SELECT lfg, lfg_games, bell, alerts FROM push_preferences WHERE user_id = $1", uid)
    devices = await db.fetchval("SELECT COUNT(*) FROM push_subscriptions WHERE user_id = $1", uid) or 0
    prefs = row or {"lfg": True, "lfg_games": [], "bell": False, "alerts": False}
    return {
        "lfg": prefs["lfg"],
        "lfg_games": list(prefs["lfg_games"]),
        "bell": prefs["bell"],
        "alerts": prefs["alerts"],
        "subscribed": devices > 0,
        "can_alerts": bool(user.get("is_admin")),
    }


@router.put("/preferences")
@limiter.limit("30/minute")
async def put_preferences(request: Request, body: Preferences, user: dict = Depends(get_current_user)):
    if body.alerts and not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Les alertes d'administration sont réservées aux administrateurs")
    await db.execute(
        """INSERT INTO push_preferences (user_id, lfg, lfg_games, bell, alerts)
           VALUES ($1, $2, $3, $4, $5)
           ON CONFLICT (user_id) DO UPDATE
              SET lfg = EXCLUDED.lfg, lfg_games = EXCLUDED.lfg_games,
                  bell = EXCLUDED.bell, alerts = EXCLUDED.alerts""",
        int(user["sub"]), body.lfg, body.lfg_games, body.bell, body.alerts,
    )
    return {"ok": True}


@router.post("/subscriptions")
@limiter.limit("20/minute")
async def subscribe(request: Request, body: Subscription, user: dict = Depends(get_current_user)):
    if not push_enabled():
        raise HTTPException(status_code=503, detail="Les notifications ne sont pas disponibles pour l'instant")
    if not endpoint_allowed(body.endpoint):
        raise HTTPException(status_code=422, detail="Service de notifications non pris en charge")
    uid = int(user["sub"])
    devices = await db.fetchval("SELECT COUNT(*) FROM push_subscriptions WHERE user_id = $1", uid) or 0
    if devices >= MAX_DEVICES:
        raise HTTPException(status_code=409, detail="Trop d'appareils abonnés : retirez-en un d'abord")
    if devices == 0:
        # Premier abonnement : les annonces des jeux du membre sont précochées (modifiable ensuite).
        games = await bot_get(f"/discord/members/{uid}/games")
        await db.execute(
            """INSERT INTO push_preferences (user_id, lfg_games) VALUES ($1, $2)
               ON CONFLICT (user_id) DO NOTHING""",
            uid, list((games or {}).get("games", [])),
        )
    ua: Optional[str] = (request.headers.get("user-agent") or "")[:300] or None
    await db.execute(
        """INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, user_agent)
           VALUES ($1, $2, $3, $4, $5)
           ON CONFLICT (endpoint) DO UPDATE
              SET user_id = EXCLUDED.user_id, p256dh = EXCLUDED.p256dh,
                  auth = EXCLUDED.auth, user_agent = EXCLUDED.user_agent""",
        uid, body.endpoint, body.keys.p256dh, body.keys.auth, ua,
    )
    return {"ok": True}


@router.delete("/subscriptions")
@limiter.limit("20/minute")
async def unsubscribe(request: Request, body: Unsubscribe, user: dict = Depends(get_current_user)):
    await db.execute("DELETE FROM push_subscriptions WHERE endpoint = $1 AND user_id = $2",
                     body.endpoint, int(user["sub"]))
    return {"ok": True}
