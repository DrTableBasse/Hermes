"""« Vérifier » et « Envoyer un essai » : le bot contrôle un réglage, ou envoie un message d'exemple dans le salon
d'essai du staff. Chaque cible demande le droit qui permet de la modifier."""
import os
import re
from datetime import datetime, timezone

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request

import bot_client
from alert_format import build_embed
from discord_webhook import send_webhook
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_any_permission, require_permission
from routes import admin
from routes.settings import ADMIN_ONLY_SETTINGS, SUPERSEDED_SETTINGS
from settings_registry import SETTINGS

router = APIRouter(tags=["checks"])

# Salons et rôles réglés hors du registre, avec le droit de la page où ils se règlent.
EXTRA = {
    "events:announce": "settings.manage",
    "events:category": "settings.manage",
    "ads:channel": "settings.manage",
    "voice:category": "settings.manage",
    "automod:log": "settings.manage",
    "automod:mute": "settings.manage",
    "tickets:panel": "tickets.manage",
}
KEYS = ("keys:twitch", "keys:youtube")

# Essais : le droit de la page d'où se règle le message ; ``stream:<id>`` pour une fiche de streamer.
TESTS = {
    "welcome": "settings.manage",
    "goodbye": "settings.manage",
    "birthday": "settings.manage",
    "tenure": "settings.manage",
    "event": "settings.manage",
    "ad": "settings.manage",
    "suggestion": "settings.manage",
    "mod_report": "settings.manage",
    "ticket_panel": "tickets.manage",
    "startup": "settings.manage",
    "confession": "settings.manage",
    "anime": "settings.manage",
    "reaction_roles": "settings.manage",
    "bump_reminder": "settings.manage",
    "bump_log": "settings.manage",
    "general_log": "settings.manage",
    "admin_log": "settings.manage",
    "voice_log": "settings.manage",
    "message_log": "settings.manage",
    "health_alert": "settings.manage",
}
_STREAM = re.compile(r"^stream:\d{1,18}$")
_GAME = re.compile(r"^game:[a-z0-9_-]{1,64}$")


def _admins_only(user: dict) -> None:
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")


def require_target(user: dict, target: str) -> None:
    """403 sans le droit de la cible, 404 pour une cible inconnue."""
    if target in EXTRA:
        require_permission(user, EXTRA[target])
        return
    if target in KEYS:
        _admins_only(user)
        return
    if _STREAM.match(target):
        require_permission(user, "streamers.manage")
        return
    if _GAME.match(target):
        require_permission(user, "games.manage")
        return
    kind, _, key = target.partition(":")
    require_permission(user, "settings.manage")
    if kind != "setting" or key not in SETTINGS or key in SUPERSEDED_SETTINGS:
        raise HTTPException(status_code=404, detail="Rien à vérifier pour cette cible")
    if key in ADMIN_ONLY_SETTINGS:
        _admins_only(user)


@router.get("/admin/checks/{target}")
@limiter.limit("20/minute")
async def check(request: Request, target: str, user: dict = Depends(get_current_user)):
    require_target(user, target)
    # Une plateforme peut mettre 10 s à répondre : le bot, lui, ne doit pas passer pour muet.
    answer = await bot_client.bot_get(f"/checks/{target}", timeout=20)
    if answer is None:
        raise HTTPException(status_code=502, detail="Le bot n'a pas pu faire la vérification")
    if answer.get("status") == "unreachable":
        # 424 et non 5xx : le bot va bien, le site ne doit pas dire qu'il s'est viandé.
        raise HTTPException(status_code=424, detail="La plateforme ne répond pas : réessaie dans un moment")
    return answer


@router.get("/admin/tests/status")
@limiter.limit("60/minute")
async def test_status(request: Request, user: dict = Depends(get_current_user)):
    """Le salon d'essai est-il prêt ? Sinon les boutons le disent au lieu de s'activer."""
    require_any_permission(user, "settings.manage", "streamers.manage", "tickets.manage", "games.manage")
    answer = await bot_client.bot_get("/tests/status", timeout=5)
    if answer is None:
        raise HTTPException(status_code=502, detail="Bot injoignable")
    return answer


# Simulations : le droit de la page d'où la règle se modifie.
SIMULATIONS = {"purchase": "settings.manage", "quest": "quests.manage", "command": "settings.manage",
               "ticket": "tickets.manage", "event": "settings.manage", "automod": "moderation.view",
               "ad": "settings.manage", "suggestion": "settings.manage"}


class SimulationBody(BaseModel):
    member_id: str = Field(pattern=r"^\d{15,20}$")
    target: str = Field(min_length=1, max_length=1000)


@router.post("/admin/simulations/{kind}")
@limiter.limit("30/minute")
async def simulate(request: Request, kind: str, body: SimulationBody, user: dict = Depends(get_current_user)):
    """« Simuler » : ce qui se passerait pour ce membre. Rien n'est écrit, donc rien au journal des actions."""
    right = SIMULATIONS.get(kind)
    if right is None:
        require_permission(user, "settings.manage")
        raise HTTPException(status_code=404, detail="Simulation inconnue")
    require_permission(user, right)
    answer = await bot_client.bot_post(f"/simulations/{kind}", json=body.model_dump(), timeout=15)
    if answer is None:
        raise HTTPException(status_code=502, detail="Le bot n'a pas pu faire la simulation")
    return answer


@router.post("/admin/tests/alert")
@limiter.limit("5/minute")
async def test_alert(request: Request, user: dict = Depends(get_current_user)):
    """Une alerte d'essai par le webhook, depuis web-api : le chemin des vraies alertes, sans passer par le bot."""
    _admins_only(user)
    actor = int(user["sub"])
    if not os.getenv("ALERT_WEBHOOK_URL", "").strip():
        error = HTTPException(status_code=409, detail="Aucun webhook d'alerte n'est configuré (ALERT_WEBHOOK_URL)")
    else:
        embed = build_embed("Alerte d'essai", "Envoyée depuis le site : tout va bien, aucune action à faire.",
                            0x5865F2, [("Service", "web-api"), ("Version", os.getenv("GIT_SHA") or "inconnue")],
                            datetime.now(timezone.utc))
        if await send_webhook(embed=embed):  # sans ``kind`` : aucun ping
            await admin._log("test_alert", actor)
            return {"message": "Alerte d'essai envoyée dans le salon d'alertes."}
        error = HTTPException(status_code=409, detail="Discord n'a pas accepté l'alerte : vérifie le webhook")
    await admin._log_failure("test_alert", actor, error)
    raise error


@router.post("/admin/tests/{target}")
# Un seul compteur pour toutes les cibles : sinon slowapi en tient un par adresse.
@limiter.shared_limit("5/minute", scope="test-send")
async def test_send(request: Request, target: str, user: dict = Depends(get_current_user)):
    if _STREAM.match(target):
        right = "streamers.manage"
    else:
        right = "games.manage" if _GAME.match(target) else TESTS.get(target)
    if right is None:
        require_permission(user, "settings.manage")
        raise HTTPException(status_code=404, detail="Aucun essai pour cette cible")
    require_permission(user, right)
    actor = int(user["sub"])
    details = {"cible": target}
    answer = await bot_client.bot_post(f"/tests/{target}", json={"actor_id": str(actor)}, timeout=15)
    if answer is None:
        # Délai ou erreur du bot : le message est peut-être parti quand même.
        error = HTTPException(status_code=502,
                              detail="Le bot n'a pas confirmé l'envoi : regarde le salon d'essai avant de réessayer")
    elif answer.get("status") != "ok":
        # 409 et non 5xx : un essai qui ne part pas est un résultat, pas une panne.
        error = HTTPException(status_code=409, detail=answer.get("message") or "L'essai n'est pas parti")
    else:
        await admin._log("test_send", actor, None, details, target_name=answer.get("name") or target)
        return {"message": answer["message"]}
    await admin._log_failure("test_send", actor, error, details=details, target_name=target)
    raise error
