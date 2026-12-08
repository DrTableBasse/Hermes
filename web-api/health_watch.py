"""Surveillance du bot par web-api : pouls, webhook Discord, compteur de réponses 5xx.

Toutes les minutes : le bot est vivant si son dernier pouls (``bot_heartbeats``) a au plus 3 minutes
et si son API interne répond. Trois constats de suite → alerte par webhook ; « rétabli » au retour.
Les réponses 5xx sont comptées par ``ServerErrorCounter`` (seuil 10 sur 5 minutes).
"""
import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

import database as db
import push_jobs
from alert_format import KIND_STYLE, build_embed, log_filename, prepare_logs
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
    "journal": "🟠 Le journal du site n'est plus écrit ({t}).",
}


_TITLES = {
    "bot_down": "🔴 Hermes : le bot ne répond plus",
    "bot_still_down": "🔴 Hermes : le bot ne répond toujours pas",
    "bot_recovered": "🟢 Hermes : le bot est rétabli",
    "api_errors": "🟠 Le site renvoie beaucoup d'erreurs serveur",
    "journal": "🟠 Le journal du site n'est plus écrit",
    "rgpd_purge": "🟠 La purge RGPD ne tourne pas",
}

# Dernier contrôle du bot (champs de l'embed) : mis à jour par ``bot_alive``.
last_check: dict = {"heartbeat_age_s": None, "api_ok": None}


def format_alert(kind: str, now: datetime) -> str:
    return _MESSAGES[kind].format(t=now.astimezone(PARIS).strftime("%H:%M"))


def log_paths(*names: str) -> list:
    """Chemins des fichiers de logs partagés (``LOG_DIR``) ; liste vide si le dossier n'est pas configuré."""
    directory = os.getenv("LOG_DIR")
    return [os.path.join(directory, n) for n in names] if directory else []


def bot_fields(now: datetime, fails: int) -> list:
    """Champs de l'embed d'une alerte « bot en panne »."""
    age = last_check["heartbeat_age_s"]
    api = last_check["api_ok"]
    return [
        ("Service", "bot"),
        ("Détecté à", now.astimezone(PARIS).strftime("%H:%M")),
        ("Échecs consécutifs", str(fails)),
        ("Dernier pouls", "aucun" if age is None else f"il y a {age} s"),
        ("API interne du bot", "inconnu" if api is None else ("répond" if api else "ne répond pas")),
        ("Version", os.getenv("GIT_SHA") or "inconnue"),
    ]


async def bot_alive(now: datetime) -> Optional[bool]:
    """Vrai/faux selon le pouls et l'API interne ; ``None`` si la base est illisible (état inconnu)."""
    try:
        last = await db.fetchval("SELECT MAX(minute) FROM bot_heartbeats")
    except Exception:
        last_check.update(heartbeat_age_s=None, api_ok=None)
        return None
    last_check.update(heartbeat_age_s=None if last is None else int((now - last).total_seconds()), api_ok=None)
    if last is None or now - last > HEARTBEAT_MAX_AGE:
        return False
    api_ok = (await bot_get("/health")) is not None
    last_check["api_ok"] = api_ok
    return api_ok


async def watch_step(tracker: DownTracker, alive: Optional[bool], mono: float, now: datetime,
                     send: Callable[[str, str], Awaitable[None]]) -> None:
    """Enregistre un constat (``None`` : inconnu, ignoré) et envoie ``send(texte, kind)`` d'un changement d'état."""
    if alive is None:
        return
    kind = {
        Transition.DOWN: "bot_down",
        Transition.STILL_DOWN: "bot_still_down",
        Transition.RECOVERED: "bot_recovered",
    }.get(tracker.record(alive, mono))
    if kind:
        await send(format_alert(kind, now), kind)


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
    fails = 0  # constats « bot en panne » de suite (champ de l'embed)
    while True:
        try:
            now = datetime.now(timezone.utc)
            alive = await bot_alive(now)
            if alive is False:
                fails += 1
            elif alive:
                fails = 0

            async def send(text: str, kind: str) -> None:
                await _emit(text, kind, fields=bot_fields(now, fails),
                            log_files=log_paths("bot.log", "web-api.log"), service="bot")

            await watch_step(tracker, alive, time.monotonic(), now, send)
            if errors.pending:
                errors.pending = False
                await _emit(format_alert("api_errors", now), "api_errors",
                            fields=[("Service", "web-api"), ("Détecté à", now.astimezone(PARIS).strftime("%H:%M")),
                                    ("Version", os.getenv("GIT_SHA") or "inconnue")],
                            log_files=log_paths("web-api.log"), service="web-api")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Surveillance du bot en échec", exc_info=True)
        await asyncio.sleep(interval)


async def _send_rich(text: str, kind: str, fields, log_files, service: str) -> None:
    """Embed + ping + fichier de logs nettoyé ; si l'envoi avec fichier est refusé, on réessaie sans."""
    now = datetime.now(timezone.utc)
    logs = prepare_logs(list(log_files)) if log_files else ""
    embed = build_embed(_TITLES.get(kind, text), text, KIND_STYLE[kind][0], fields, now,
                        logs_omitted=logs is None)
    file = (log_filename(service, now), logs.encode("utf-8")) if logs else None
    if not await send_webhook("", embed=embed, file=file, kind=kind) and file is not None:
        await send_webhook("", embed=embed, kind=kind)


async def _emit(text: str, kind: Optional[str] = None, fields=(), log_files=(), service: str = "web-api") -> None:
    """Webhook (texte seul, ou embed riche si ``kind``) puis notification push aux admins ; ne lève jamais."""
    if kind is None:
        await send_webhook(text)
    else:
        try:
            await _send_rich(text, kind, fields, log_files, service)
        except Exception:
            logger.warning("Alerte enrichie impossible, envoi du texte seul", exc_info=True)
            await send_webhook(text)
    await push_jobs.notify_admins("Alerte Hermes", text)
