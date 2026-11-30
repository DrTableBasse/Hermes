"""Surveillance du bot par web-api : pouls, webhook Discord, compteur de réponses 5xx.

Toutes les minutes : le bot est vivant si son dernier pouls (``bot_heartbeats``) a au plus 3 minutes
et si son API interne répond. Trois constats de suite → alerte par webhook ; « rétabli » au retour.
Les réponses 5xx sont comptées par ``ServerErrorCounter`` (seuil 10 sur 5 minutes).
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

import database as db
import push_jobs
from alerting import DownTracker, RateWindow, Transition
from bot_client import bot_get
from discord_webhook import send_webhook

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
HEARTBEAT_MAX_AGE = timedelta(minutes=3)

_MESSAGES = {
    "bot_down": "🔴 Hermes : le bot ne répond plus (depuis {t}). Les commandes Discord sont indisponibles.",
    "bot_still_down": "🔴 Hermes : le bot ne répond toujours pas ({t}).",
    "bot_recovered": "🟢 Hermes : le bot est rétabli ({t}).",
    "api_errors": "🟠 Le site renvoie beaucoup d'erreurs serveur ({t}) : consulter les journaux de web-api.",
}


def format_alert(kind: str, now: datetime) -> str:
    return _MESSAGES[kind].format(t=now.astimezone(PARIS).strftime("%H:%M"))


async def bot_alive(now: datetime) -> Optional[bool]:
    """Vrai/faux selon le pouls et l'API interne ; ``None`` si la base est illisible (état inconnu)."""
    try:
        last = await db.fetchval("SELECT MAX(minute) FROM bot_heartbeats")
    except Exception:
        return None
    if last is None or now - last > HEARTBEAT_MAX_AGE:
        return False
    return (await bot_get("/health")) is not None


async def watch_step(tracker: DownTracker, alive: Optional[bool], mono: float, now: datetime,
                     send: Callable[[str], Awaitable[None]]) -> None:
    """Enregistre un constat (``None`` : inconnu, ignoré) et envoie le message d'un changement d'état."""
    if alive is None:
        return
    kind = {
        Transition.DOWN: "bot_down",
        Transition.STILL_DOWN: "bot_still_down",
        Transition.RECOVERED: "bot_recovered",
    }.get(tracker.record(alive, mono))
    if kind:
        await send(format_alert(kind, now))


class ErrorState:
    """Drapeau levé par ``ServerErrorCounter``, lu et remis à zéro par la boucle de surveillance."""

    def __init__(self):
        self.pending = False


class ServerErrorCounter:
    """Middleware ASGI : compte les réponses 5xx et les exceptions non gérées (fenêtre de 5 minutes)."""

    def __init__(self, app, state: ErrorState, limit: int = 10, window_s: float = 300):
        self.app = app
        self.state = state
        self._window = RateWindow(limit=limit, window_s=window_s)

    def _count(self) -> None:
        if self._window.hit(time.monotonic()):
            self.state.pending = True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        counted = False

        async def tracking_send(message):
            nonlocal counted
            if message["type"] == "http.response.start" and message["status"] >= 500 and not counted:
                counted = True
                self._count()
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            if not counted:
                self._count()
            raise


errors = ErrorState()


async def watch_loop(interval: float = 60) -> None:
    """Boucle de fond lancée au démarrage ; ne s'arrête que si on l'annule."""
    tracker = DownTracker(threshold=3, renotify_s=1800)
    while True:
        try:
            now = datetime.now(timezone.utc)
            await watch_step(tracker, await bot_alive(now), time.monotonic(), now, _emit)
            if errors.pending:
                errors.pending = False
                await _emit(format_alert("api_errors", now))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Surveillance du bot en échec", exc_info=True)
        await asyncio.sleep(interval)


async def _emit(text: str) -> None:
    await send_webhook(text)
    await push_jobs.notify_admins("Alerte Hermes", text)
