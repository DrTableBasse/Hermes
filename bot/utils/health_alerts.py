"""Alertes de santé du bot : surveillance de web-api et compteur d'erreurs.

La logique d'état (``DownTracker``, ``RateWindow``) vit dans ``utils.alerting`` ; ici : les messages,
la vérification réseau, l'envoi dans Discord et le compteur de logs ERROR.
"""
import logging
import time
from datetime import datetime
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

import aiohttp
import discord

from utils import settings
from utils.alerting import DownTracker, RateWindow, Transition

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
WEB_API_HEALTH_URL = "http://web-api:8000/health"

_MESSAGES = {
    "web_api_down": "🔴 web-api ne répond plus (depuis {t}). Le site ne peut plus lire ses données.",
    "web_api_still_down": "🔴 web-api ne répond toujours pas ({t}).",
    "web_api_recovered": "🟢 web-api est rétabli ({t}).",
    "errors": "🟠 Le bot enregistre beaucoup d'erreurs ({t}) : consulter les journaux du conteneur.",
}


def format_alert(kind: str, now: datetime) -> str:
    return _MESSAGES[kind].format(t=now.astimezone(PARIS).strftime("%H:%M"))


async def check_web_api(url: str = WEB_API_HEALTH_URL, timeout: float = 5) -> bool:
    """Vrai si ``GET /health`` de web-api répond 200 ; jamais d'exception."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(url) as response:
                return response.status == 200
    except Exception:
        return False


async def watch_step(tracker: DownTracker, ok: bool, mono: float, now: datetime,
                     send: Callable[[str], Awaitable[None]]) -> None:
    """Enregistre une vérification et envoie le message du changement d'état, s'il y en a un."""
    transition = tracker.record(ok, mono)
    kind = {
        Transition.DOWN: "web_api_down",
        Transition.STILL_DOWN: "web_api_still_down",
        Transition.RECOVERED: "web_api_recovered",
    }.get(transition)
    if kind:
        await send(format_alert(kind, now))


async def send_alert(guild, text: str) -> None:
    """Poste dans ``alert_channel``, à défaut dans le journal d'administration ; sans mention, sans lever."""
    channel = await settings.configured_channel(guild, "alert_channel")
    if channel is None:
        channel = await settings.configured_channel(guild, "admin_log_channel")
    if channel is None:
        logger.warning("Alerte sans salon configuré : %s", text)
        return
    try:
        await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        logger.warning("Envoi de l'alerte impossible : %s", text, exc_info=True)


class ErrorCounterHandler(logging.Handler):
    """Compte les enregistrements de niveau ERROR ; ``pending`` passe à vrai quand le seuil est franchi.

    ``emit`` peut être appelé depuis n'importe quel thread : il ne fait que lever un drapeau, lu et
    remis à zéro par la tâche de surveillance.
    """

    def __init__(self, limit: int = 20, window_s: float = 300):
        super().__init__(level=logging.ERROR)
        self._window = RateWindow(limit=limit, window_s=window_s)
        self.pending = False

    def emit(self, record: logging.LogRecord) -> None:
        if self._window.hit(time.monotonic()):
            self.pending = True
