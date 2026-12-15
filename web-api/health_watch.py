"""Surveillance par web-api : pouls du bot, erreurs avec leur trace, webhook Discord.

Toutes les minutes : le bot est vivant si son dernier pouls (``bot_heartbeats``) a au plus 3 minutes
et si son API interne répond. Trois constats de suite → alerte par webhook ; « rétabli » au retour.
Toutes les 15 secondes, les ``ERROR`` captés partent au webhook (anti-bruit de ``error_reports``).
"""
import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

import bot_client
import database as db
import leader
import push_jobs
import shared_state
from alert_format import KIND_STYLE, build_embed, log_bytes, log_filename, prepare_logs, redact
from alerting import DownTracker, Transition
from bot_client import bot_get
from discord_webhook import send_webhook
from error_reports import DAY, HOUR, HOURLY_MAX, ErrorCapture, ReportPolicy

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
HEARTBEAT_MAX_AGE = timedelta(minutes=3)
# Installée par main.py, vidée par ``report_loop``.
error_capture = ErrorCapture(str(Path(__file__).resolve().parent))

_MESSAGES = {
    "bot_down": "🔴 Hermes : le bot ne répond plus (depuis {t}). Les commandes Discord sont indisponibles.",
    "bot_still_down": "🔴 Hermes : le bot ne répond toujours pas ({t}).",
    "bot_recovered": "🟢 Hermes : le bot est rétabli ({t}).",
    "journal": "🟠 Le journal du site n'est plus écrit ({t}).",
}


_TITLES = {
    "bot_down": "🔴 Hermes : le bot ne répond plus",
    "bot_still_down": "🔴 Hermes : le bot ne répond toujours pas",
    "bot_recovered": "🟢 Hermes : le bot est rétabli",
    "crash": "🔴 Hermes : erreur dans web-api",
    "crash_repeat": "🟠 Hermes : une erreur de web-api se répète",
    "crash_overflow": "🟠 Hermes : trop d'erreurs différentes dans web-api",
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
        bot_client.bot_is_down = kind != "bot_recovered"
        await shared_state.set_flag("bot_down", bot_client.bot_is_down)  # lu par les autres workers
        await send(format_alert(kind, now), kind)


def _short(summary: str) -> str:
    """Résumé nettoyé puis coupé ; vide si le nettoyage échoue."""
    try:
        return redact(summary)[:200]
    except Exception:
        return ""


async def report_errors(events, policy: ReportPolicy, mono: float, now: datetime) -> list:
    """Envoie les erreurs captées que l'anti-bruit laisse passer ; renvoie celles à réessayer.

    Pas de push pour les répétitions ni pour les nouvelles tentatives.
    """
    unsent = []
    for event in events:
        decision = policy.decide(event.signature, mono)
        if decision.kind is None:
            continue
        # Plusieurs workers : l'anti-bruit de chacun est complété par des réservations partagées (Redis),
        # pour garder un envoi par heure, un ping par jour et 10 alertes par heure pour tout web-api.
        kind = decision.kind
        sent_key = f"alerts:sent:{event.signature}"
        if kind != "crash_overflow" and not await shared_state.claim(sent_key, HOUR):
            continue  # un autre worker l'a envoyée dans l'heure
        if kind == "crash_overflow" or await shared_state.count_in_window("alerts:hour", HOUR) > HOURLY_MAX:
            if kind != "crash_overflow":
                await shared_state.release(sent_key)
            if await shared_state.claim("alerts:overflow", HOUR):
                await _emit("Les erreurs suivantes ne sont plus envoyées pendant une heure : voir les journaux.",
                            "crash_overflow", fields=[("Service", "web-api")])
            continue
        ping_key = f"alerts:ping:{event.signature}"
        pinged = kind == "crash" and await shared_state.claim(ping_key, DAY)
        if kind == "crash" and not pinged:
            kind = "crash_repeat"
        if not await _emit(
                    _short(event.summary) or event.signature, kind,
                    fields=[("Service", "web-api"), ("Erreur", event.signature),
                            ("Occurrences", str(decision.count)),
                            ("Détecté à", now.astimezone(PARIS).strftime("%H:%M")),
                            ("Version", os.getenv("GIT_SHA") or "inconnue")],
                    log_files=log_paths("web-api.log"), trace=event.trace,
                    push=kind != "crash_repeat" and event.attempts == 0):
            policy.undo(event.signature)
            await shared_state.release(sent_key)
            if pinged:
                await shared_state.release(ping_key)
            unsent.append(event)
    return unsent


async def report_loop(interval: float = 15) -> None:
    """Boucle de fond : vide la file des erreurs ; ne s'arrête que si on l'annule."""
    policy = ReportPolicy()
    while True:
        try:
            if not leader.is_leader:  # seul le chef surveille le bot ; les autres lisent son constat
                shared = await shared_state.get_flag("bot_down")
                if shared is not None:
                    bot_client.bot_is_down = shared
            error_capture.requeue(await report_errors(
                error_capture.drain(), policy, time.monotonic(), datetime.now(timezone.utc)))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Envoi des erreurs en échec", exc_info=True)
        await asyncio.sleep(interval)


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
            # Reposé à chaque passage : un nouveau chef corrige un drapeau laissé par l'ancien.
            await shared_state.set_flag("bot_down", bot_client.bot_is_down)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Surveillance du bot en échec", exc_info=True)
        await asyncio.sleep(interval)


def _attachment(trace: str, log_files) -> Optional[str]:
    """Contenu du fichier joint, nettoyé ; ``None`` si le nettoyage échoue (alors rien n'est joint)."""
    logs = prepare_logs(list(log_files)) if log_files else ""
    if logs is None or not trace:
        return logs
    try:
        clean = redact(trace)
    except Exception:
        return None
    return f"{clean}\n--- journaux ---\n{logs}" if logs else clean


async def _send_rich(text: str, kind: str, fields, log_files, service: str, trace: str = "") -> bool:
    """Embed + ping + fichier de logs nettoyé ; si l'envoi avec fichier est refusé, on réessaie sans."""
    now = datetime.now(timezone.utc)
    logs = _attachment(trace, log_files)
    embed = build_embed(_TITLES.get(kind, text), text, KIND_STYLE[kind][0], fields, now,
                        logs_omitted=logs is None)
    file = (log_filename(service, now), log_bytes(logs)) if logs else None
    sent = await send_webhook("", embed=embed, file=file, kind=kind)
    if not sent and file is not None:
        sent = await send_webhook("", embed=embed, kind=kind)
    return sent


async def _emit(text: str, kind: Optional[str] = None, fields=(), log_files=(), service: str = "web-api",
                trace: str = "", push: bool = True) -> bool:
    """Webhook (texte seul, ou embed riche si ``kind``) puis notification push aux admins ; ne lève jamais."""
    if kind is None:
        sent = await send_webhook(text)
    else:
        try:
            sent = await _send_rich(text, kind, fields, log_files, service, trace)
        except Exception:
            logger.warning("Alerte enrichie impossible, envoi du texte seul", exc_info=True)
            sent = await send_webhook(text)
    if push:
        await push_jobs.notify_admins("Alerte Hermes", text)
    return sent
