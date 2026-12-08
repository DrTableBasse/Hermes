"""GET /me/export : le membre connecté télécharge ses données (RGPD).

L'identité vient de la session, jamais d'un paramètre. Rien n'est écrit ni conservé.
"""
import asyncio
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response

from middleware.auth_middleware import get_current_user
from rgpd.export import archive_name, build_export

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/me", tags=["me"])

LIMIT, WINDOW_S, TIMEOUT_S = 3, 24 * 3600, 60
MAX_RUNNING = 2  # tous membres confondus : un export charge tout en mémoire

# Par membre (le limiteur slowapi compte par adresse IP). En mémoire : remis à zéro au redémarrage.
_done: dict[str, list[float]] = {}
_running: set[str] = set()


def reset_limits() -> None:
    _done.clear()
    _running.clear()


@router.get("/export")
async def export_me(user: dict = Depends(get_current_user)) -> Response:
    sub = str(user["sub"])
    if sub in _running:
        raise HTTPException(status_code=409, detail="Un export est déjà en préparation.")
    if len(_running) >= MAX_RUNNING:
        raise HTTPException(status_code=503, detail="Trop d'exports en cours, réessaie dans une minute.")
    recent = [t for t in _done.get(sub, []) if time.monotonic() - t < WINDOW_S]
    if len(recent) >= LIMIT:
        raise HTTPException(status_code=429, detail="Limite de 3 exports par 24 h atteinte.")
    _running.add(sub)
    try:
        now = datetime.now(timezone.utc)
        try:
            archive = await asyncio.wait_for(build_export(int(sub), now), TIMEOUT_S)
        except asyncio.TimeoutError:
            logger.error("Export RGPD : plus de %s s", TIMEOUT_S)
            raise HTTPException(status_code=504, detail="La préparation a pris trop de temps.")
        _done[sub] = recent + [time.monotonic()]  # seuls les exports réussis comptent
    finally:
        _running.discard(sub)
    return Response(archive, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{archive_name(now)}"',
        "Cache-Control": "no-store",
    })
