"""Alertes de santé du bot : surveillance de web-api et compteur d'erreurs.

La logique d'état (``DownTracker``, ``RateWindow``) vit dans ``utils.core.alerting`` ; ici : les messages,
la vérification réseau, l'envoi dans Discord et le compteur de logs ERROR.
"""
import io
import logging
import os
import time
from datetime import datetime, timezone
from typing import Awaitable, Callable, NamedTuple, Optional, Sequence
from zoneinfo import ZoneInfo

import aiohttp
import discord

from utils.core import settings
from utils.core.alert_format import KIND_STYLE, build_embed, log_filename, mention_for, prepare_logs
from utils.core.alerting import DownTracker, RateWindow, Transition

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
WEB_API_HEALTH_URL = "http://web-api:8000/health"

_MESSAGES = {
    "web_api_down": "🔴 web-api ne répond plus (depuis {t}). Le site ne peut plus lire ses données.",
    "web_api_still_down": "🔴 web-api ne répond toujours pas ({t}).",
    "web_api_recovered": "🟢 web-api est rétabli ({t}).",
    "errors": "🟠 Le bot enregistre beaucoup d'erreurs ({t}) : consulter les journaux du conteneur.",
}


_TITLES = {
    "web_api_down": "🔴 web-api ne répond plus",
    "web_api_still_down": "🔴 web-api ne répond toujours pas",
    "web_api_recovered": "🟢 web-api est rétabli",
    "errors": "🟠 Le bot enregistre beaucoup d'erreurs",
}


class HealthResult(NamedTuple):
    ok: bool
    detail: str


def format_alert(kind: str, now: datetime) -> str:
    return _MESSAGES[kind].format(t=now.astimezone(PARIS).strftime("%H:%M"))


async def probe_web_api(url: str = WEB_API_HEALTH_URL, timeout: float = 5) -> HealthResult:
    """``GET /health`` de web-api : réponse 200 ou non, et le détail utile au débogage ; jamais d'exception."""
    start = time.monotonic()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(url) as response:
                ms = int((time.monotonic() - start) * 1000)
                return HealthResult(response.status == 200, f"HTTP {response.status} en {ms} ms")
    except Exception as e:
        return HealthResult(False, type(e).__name__)


async def check_web_api(url: str = WEB_API_HEALTH_URL, timeout: float = 5) -> bool:
    """Vrai si ``GET /health`` de web-api répond 200 ; jamais d'exception."""
    return (await probe_web_api(url, timeout)).ok


def log_paths(*names: str) -> list:
    """Chemins des fichiers de logs partagés (``LOG_DIR``) ; liste vide si le dossier n'est pas configuré."""
    directory = os.getenv("LOG_DIR")
    return [os.path.join(directory, n) for n in names] if directory else []


def web_api_fields(now: datetime, fails: int, detail: str) -> list:
    """Champs de l'embed d'une alerte web-api."""
    return [
        ("Service", "web-api"),
        ("Détecté à", now.astimezone(PARIS).strftime("%H:%M")),
        ("Échecs consécutifs", str(fails)),
        ("Dernier contrôle", detail),
        ("Version", os.getenv("GIT_SHA") or "inconnue"),
    ]


async def watch_step(tracker: DownTracker, ok: bool, mono: float, now: datetime,
                     send: Callable[[str, str], Awaitable[None]]) -> None:
    """Enregistre une vérification et envoie ``send(texte, kind)`` pour le changement d'état, s'il y en a un."""
    transition = tracker.record(ok, mono)
    kind = {
        Transition.DOWN: "web_api_down",
        Transition.STILL_DOWN: "web_api_still_down",
        Transition.RECOVERED: "web_api_recovered",
    }.get(transition)
    if kind:
        await send(format_alert(kind, now), kind)


async def send_alert(guild, text: str, *, kind: Optional[str] = None, fields: Sequence = (),
                     log_files: Sequence = (), service: str = "bot",
                     now: Optional[datetime] = None) -> None:
    """Poste dans ``alert_channel``, à défaut dans le journal d'administration ; ne lève jamais.

    Sans ``kind`` : texte seul, sans mention. Avec ``kind`` : embed, ping de ``ALERT_PING_USER_ID`` pour
    les alertes graves (seul cet identifiant peut être mentionné) et fichier ``logs-<service>-….txt``
    des ``log_files``, nettoyé de tout secret. Si l'envoi avec fichier est refusé, on réessaie sans.
    """
    channel = await settings.configured_channel(guild, "alert_channel")
    if channel is None:
        channel = await settings.configured_channel(guild, "admin_log_channel")
    if channel is None:
        logger.warning("Alerte sans salon configuré : %s", text)
        return
    if kind is None:
        try:
            await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            logger.warning("Envoi de l'alerte impossible : %s", text, exc_info=True)
        return

    now = now or datetime.now(timezone.utc)
    content, allowed = mention_for(kind, os.getenv("ALERT_PING_USER_ID"))
    mentions = discord.AllowedMentions(everyone=False, roles=False,
                                       users=[discord.Object(id=int(u)) for u in allowed.get("users", [])])
    logs = prepare_logs(list(log_files)) if log_files else ""
    color = KIND_STYLE[kind][0]
    embed = discord.Embed.from_dict(build_embed(_TITLES.get(kind, text), text, color, fields, now,
                                                logs_omitted=logs is None))
    attempts = [{"embed": embed}]
    if logs:
        attempts.insert(0, {"embed": embed, "file": discord.File(io.BytesIO(logs.encode("utf-8")),
                                                                 filename=log_filename(service, now))})
    for extra in attempts:
        try:
            await channel.send(content=content or None, allowed_mentions=mentions, **extra)
            return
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
