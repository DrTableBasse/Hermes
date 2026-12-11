"""« Vérifier » : le bot contrôle un réglage sans rien envoyer ni écrire. Chaque cible demande le droit qui permet de
la modifier."""
from fastapi import APIRouter, Depends, HTTPException, Request

import bot_client
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_permission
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
