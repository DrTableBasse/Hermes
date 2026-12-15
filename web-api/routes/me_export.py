"""GET /me/export : le membre connecté télécharge ses données (RGPD).

L'identité vient de la session, jamais d'un paramètre. Rien n'est écrit ni conservé.
"""
import asyncio
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response

import shared_state
from middleware.auth_middleware import get_current_user
from rgpd.export import archive_name, build_export

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/me", tags=["me"])

LIMIT, WINDOW_S, TIMEOUT_S = 3, 24 * 3600, 60
MAX_RUNNING = 2  # tous membres confondus : un export charge tout en mémoire

# Par membre (le limiteur slowapi compte par adresse IP). Avec Redis (plusieurs workers), quotas communs à
# tous les workers ; sans Redis (tests, processus seul), en mémoire, remis à zéro au redémarrage.
_done: dict[str, list[float]] = {}
_running: set[str] = set()

def _unavailable() -> HTTPException:  # neuve à chaque refus : une instance partagée garderait toutes ses traces
    return HTTPException(status_code=503, detail="Export indisponible pour l'instant, réessaie dans une minute.")


def reset_limits() -> None:
    _done.clear()
    _running.clear()


class _Quota:
    """Un export en cours par membre, ``MAX_RUNNING`` en tout, ``LIMIT`` réussis par ``WINDOW_S``."""

    async def enter(self, sub: str) -> None:
        raise NotImplementedError

    async def succeeded(self, sub: str) -> None:
        raise NotImplementedError

    async def leave(self, sub: str) -> None:
        raise NotImplementedError


class _LocalQuota(_Quota):
    def __init__(self):
        self.entered = False  # un refus ne libère jamais l'export en cours d'une autre requête

    async def enter(self, sub):
        if sub in _running:
            raise HTTPException(status_code=409, detail="Un export est déjà en préparation.")
        if len(_running) >= MAX_RUNNING:
            raise HTTPException(status_code=503, detail="Trop d'exports en cours, réessaie dans une minute.")
        recent = [t for t in _done.get(sub, []) if time.monotonic() - t < WINDOW_S]
        if len(recent) >= LIMIT:
            raise HTTPException(status_code=429, detail="Limite de 3 exports par 24 h atteinte.")
        _done[sub] = recent
        _running.add(sub)
        self.entered = True

    async def succeeded(self, sub):
        _done[sub] = _done.get(sub, []) + [time.monotonic()]  # seuls les exports réussis comptent

    async def leave(self, sub):
        if self.entered:
            _running.discard(sub)


class _SharedQuota(_Quota):
    """Dans Redis. Redis en panne : refus (503), jamais un quota accordé à l'aveugle."""
    HOLD_S = TIMEOUT_S + 30  # un worker mort en plein export ne bloque personne au-delà

    def __init__(self):
        self.mine = False
        self.slot = None

    async def enter(self, sub):
        try:
            self.mine = await shared_state.claim_strict(f"export:running:{sub}", self.HOLD_S)
            if not self.mine:
                raise HTTPException(status_code=409, detail="Un export est déjà en préparation.")
            for i in range(MAX_RUNNING):
                if await shared_state.claim_strict(f"export:slot:{i}", self.HOLD_S):
                    self.slot = f"export:slot:{i}"
                    break
            if self.slot is None:
                raise HTTPException(status_code=503, detail="Trop d'exports en cours, réessaie dans une minute.")
            if await shared_state.window_count(f"export:done:{sub}", WINDOW_S, time.time()) >= LIMIT:
                raise HTTPException(status_code=429, detail="Limite de 3 exports par 24 h atteinte.")
        except HTTPException:
            raise
        except Exception as e:
            logger.warning("Export RGPD : Redis injoignable (%s)", type(e).__name__)
            raise _unavailable()

    async def succeeded(self, sub):
        try:
            await shared_state.window_add(f"export:done:{sub}", WINDOW_S, time.time())
        except Exception as e:  # l'archive est prête : la remettre quand même
            logger.warning("Export RGPD : export non compté, Redis injoignable (%s)", type(e).__name__)

    async def leave(self, sub):
        if self.slot:
            await shared_state.release(self.slot)
        if self.mine:
            await shared_state.release(f"export:running:{sub}")


@router.get("/export")
async def export_me(user: dict = Depends(get_current_user)) -> Response:
    sub = str(user["sub"])
    quota = _SharedQuota() if shared_state.client() is not None else _LocalQuota()
    try:
        await quota.enter(sub)
        now = datetime.now(timezone.utc)
        try:
            archive = await asyncio.wait_for(build_export(int(sub), now), TIMEOUT_S)
        except asyncio.TimeoutError:
            logger.error("Export RGPD : plus de %s s", TIMEOUT_S)
            raise HTTPException(status_code=504, detail="La préparation a pris trop de temps.")
        await quota.succeeded(sub)
    finally:
        await quota.leave(sub)
    return Response(archive, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{archive_name(now)}"',
        "Cache-Control": "no-store",
    })
