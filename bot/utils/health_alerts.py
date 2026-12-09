"""Alertes de santé du bot : surveillance de web-api et erreurs avec leur trace.

La logique d'état (``DownTracker``) vit dans ``utils.alerting``, la capture des erreurs et l'anti-bruit
dans ``utils.error_reports`` ; ici : les messages, la vérification réseau et l'envoi dans Discord.
"""
import io
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, NamedTuple, Optional, Sequence
from zoneinfo import ZoneInfo

import aiohttp
import discord

from utils import settings
from utils.alert_format import KIND_STYLE, build_embed, log_bytes, log_filename, mention_for, prepare_logs, redact
from utils.alerting import DownTracker, Transition
from utils.error_reports import ErrorCapture, ReportPolicy

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
# Installée par main.py (avant et après uvicorn), vidée par la cog health_watch.
error_capture = ErrorCapture(str(Path(__file__).resolve().parents[1]))
WEB_API_HEALTH_URL = "http://web-api:8000/health"

_MESSAGES = {
    "web_api_down": "🔴 web-api ne répond plus (depuis {t}). Le site ne peut plus lire ses données.",
    "web_api_still_down": "🔴 web-api ne répond toujours pas ({t}).",
    "web_api_recovered": "🟢 web-api est rétabli ({t}).",
}


_TITLES = {
    "web_api_down": "🔴 web-api ne répond plus",
    "web_api_still_down": "🔴 web-api ne répond toujours pas",
    "web_api_recovered": "🟢 web-api est rétabli",
    "crash": "🔴 Hermes : erreur dans le bot",
    "crash_repeat": "🟠 Hermes : une erreur du bot se répète",
    "crash_overflow": "🟠 Hermes : trop d'erreurs différentes dans le bot",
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


def _attachment(trace: str, log_files: Sequence) -> Optional[str]:
    """Contenu du fichier joint, nettoyé ; ``None`` si le nettoyage échoue (alors rien n'est joint)."""
    logs = prepare_logs(list(log_files)) if log_files else ""
    if logs is None or not trace:
        return logs
    try:
        clean = redact(trace)
    except Exception:
        return None
    return f"{clean}\n--- journaux ---\n{logs}" if logs else clean


async def send_alert(guild, text: str, *, kind: Optional[str] = None, fields: Sequence = (),
                     log_files: Sequence = (), service: str = "bot",
                     now: Optional[datetime] = None, trace: str = "") -> bool:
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
        return False
    if kind is None:
        try:
            await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            logger.warning("Envoi de l'alerte impossible : %s", text, exc_info=True)
            return False
        return True

    now = now or datetime.now(timezone.utc)
    content, allowed = mention_for(kind, os.getenv("ALERT_PING_USER_ID"))
    mentions = discord.AllowedMentions(everyone=False, roles=False,
                                       users=[discord.Object(id=int(u)) for u in allowed.get("users", [])])
    logs = _attachment(trace, log_files)
    color = KIND_STYLE[kind][0]
    embed = discord.Embed.from_dict(build_embed(_TITLES.get(kind, text), text, color, fields, now,
                                                logs_omitted=logs is None))
    attempts = [{"embed": embed}]
    if logs:
        attempts.insert(0, {"embed": embed, "file": discord.File(io.BytesIO(log_bytes(logs)),
                                                                 filename=log_filename(service, now))})
    for extra in attempts:
        try:
            await channel.send(content=content or None, allowed_mentions=mentions, **extra)
            return True
        except Exception:
            logger.warning("Envoi de l'alerte impossible : %s", text, exc_info=True)
    return False


def _short(summary: str) -> str:
    """Résumé nettoyé puis coupé ; vide si le nettoyage échoue."""
    try:
        return redact(summary)[:200]
    except Exception:
        return ""


async def report_errors(guild, events, policy: ReportPolicy, mono: float, now: datetime) -> list:
    """Envoie les erreurs captées que l'anti-bruit laisse passer ; renvoie celles à réessayer."""
    unsent = []
    for event in events:
        decision = policy.decide(event.signature, mono)
        if decision.kind is None:
            continue
        if decision.kind == "crash_overflow":
            await send_alert(guild, "Les erreurs suivantes ne sont plus envoyées pendant une heure : "
                                    "voir les journaux du conteneur.",
                             kind=decision.kind, fields=[("Service", "bot")], now=now)
            continue
        if not await send_alert(
                guild, _short(event.summary) or event.signature, kind=decision.kind, now=now,
                         fields=[("Service", "bot"), ("Erreur", event.signature),
                                 ("Occurrences", str(decision.count)),
                                 ("Détecté à", now.astimezone(PARIS).strftime("%H:%M")),
                                 ("Version", os.getenv("GIT_SHA") or "inconnue")],
                         trace=event.trace, log_files=log_paths("bot.log"), service="bot"):
            policy.undo(event.signature)
            unsent.append(event)
    return unsent
