"""Journal du site : requêtes HTTP (table site_requests) et lien avec audit_events.

Noyau sans dépendance vers routes.* : masquage des secrets, corps nettoyé, file bornée
vidée par lot, purge à 90 jours, alerte limitée en cas d'échec. Rien ici ne doit bloquer
ni lever dans le chemin d'une requête.
"""
import asyncio
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from collections import deque
from contextvars import ContextVar
from typing import Any
from urllib.parse import parse_qsl, unquote_plus

import asyncpg

import database as db
import shared_state

logger = logging.getLogger(__name__)

# Porteur de la requête en cours : {"request_id": uuid.UUID, "user_id": int | None} ou None.
current: ContextVar[dict | None] = ContextVar("journal_current", default=None)

SENSITIVE = ("secret", "password", "token", "key")
MASK = "***"
BODY_MAX = 4096
RETENTION_DAYS = 90
QUEUE_MAX = 10_000
BATCH_MAX = 200
FLUSH_INTERVAL_S = 2
PURGE_INTERVAL_S = 24 * 3600
ALERT_INTERVAL_S = 15 * 60
OUTAGE_ALERT_S = 3 * 60  # base injoignable ou lente : rien n'est perdu, on n'alerte que si cela dure

# Pannes passagères : le lot est gardé et réessayé. Toute autre erreur vient du lot lui-même, qui
# bloquerait la file s'il y revenait. Pas d'InterfaceError : asyncpg en dérive ses refus de
# données invalides.
TRANSIENT = (asyncio.TimeoutError, OSError, asyncpg.PostgresConnectionError,
             asyncpg.OperatorInterventionError, asyncpg.InsufficientResourcesError)

_queue: deque = deque()
_dropped = 0
_failures = 0
_last_alert: float | None = None
_dropped_seen = 0
_wake: asyncio.Event | None = None
_failing_since: float | None = None


def _now() -> float:
    return time.monotonic()


def reset() -> None:
    """Remet l'état à zéro (tests)."""
    global _dropped, _failures, _last_alert, _wake, _dropped_seen, _failing_since
    _queue.clear()
    _dropped = _failures = _dropped_seen = 0
    _last_alert = None
    _wake = None
    _failing_since = None


def queue_size() -> int:
    return len(_queue)


def pending() -> list[dict]:
    """Lignes en attente d'écriture (tests)."""
    return list(_queue)


def dropped_count() -> int:
    return _dropped


def _sensitive(key: Any) -> bool:
    k = str(key).lower()
    return any(s in k for s in SENSITIVE)


def mask(value: Any) -> Any:
    """Copie où toute valeur dont la clé contient secret/password/token/key vaut ``***``."""
    if isinstance(value, dict):
        return {k: (MASK if _sensitive(k) else mask(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask(v) for v in value]
    return value


def mask_query(query: str) -> str:
    if not query:
        return query
    parts = []
    for part in query.split("&"):
        key, sep, _ = part.partition("=")
        parts.append(f"{key}={MASK}" if sep and _sensitive(unquote_plus(key)) else part)
    return "&".join(parts)


def body_for_log(content_type: str | None, raw: bytes, declared_length: int | None) -> dict:
    try:
        return _body_for_log(content_type, raw, declared_length)
    except (RecursionError, MemoryError):
        return {"_brut": "<illisible>"}


def _body_for_log(content_type: str | None, raw: bytes, declared_length: int | None) -> dict:
    base = (content_type or "").split(";")[0].strip().lower()
    if base.startswith("multipart/"):
        return {"_fichier": True, "content_type": base, "taille": declared_length}
    illisible = {"_brut": "<illisible>"}
    try:
        text = raw.decode("utf-8")
        if base == "application/x-www-form-urlencoded":
            data: Any = dict(parse_qsl(text, keep_blank_values=True))
        elif base == "application/json" or base.endswith("+json"):
            data = json.loads(text)
        else:
            return illisible
    except (UnicodeDecodeError, ValueError):
        return illisible
    masked = mask(data)
    if not isinstance(masked, dict):
        masked = {"_valeur": masked}
    dumped = json.dumps(masked, ensure_ascii=False)
    if len(dumped) <= BODY_MAX:
        return masked
    extrait = dumped[:BODY_MAX]
    out = {"_tronque": True, "extrait": extrait}
    while len(json.dumps(out)) > BODY_MAX + 100 and extrait:
        extrait = extrait[: int(len(extrait) * 0.8)]
        out = {"_tronque": True, "extrait": extrait}
    return out


def changes(before: dict, after: dict) -> dict | None:
    keys = [k for k in {**before, **after} if before.get(k) != after.get(k)]
    if not keys:
        return None
    return {
        "avant": mask({k: before.get(k) for k in keys}),
        "après": mask({k: after.get(k) for k in keys}),
    }


def enqueue(row: dict) -> None:
    """Met une ligne en file ; au-delà de 10 000, elle est perdue et comptée. Ne lève jamais."""
    global _dropped
    try:
        if len(_queue) >= QUEUE_MAX:
            _dropped += 1
            return
        if row.get("occurred_at") is None:  # l'heure de la requête, pas celle d'une écriture retardée
            row["occurred_at"] = datetime.now(timezone.utc)
        _queue.append(row)
        # Pendant une panne, seul le passage périodique réessaie.
        if len(_queue) >= BATCH_MAX and _wake is not None and _failing_since is None:
            _wake.set()
    except Exception:
        logger.warning("journal: mise en file impossible", exc_info=True)


_INSERT = """INSERT INTO site_requests
    (id, method, path, route, query, status, duration_ms, user_id, ip, user_agent, body, occurred_at)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, COALESCE($12, NOW()))
    ON CONFLICT (id) DO NOTHING"""


def _params(row: dict) -> tuple:
    body = row.get("body")
    return (
        row.get("id") or uuid.uuid4(), row["method"], row["path"], row.get("route"),
        row.get("query"), row["status"], row["duration_ms"], row.get("user_id"),
        row.get("ip"), row.get("user_agent"),
        None if body is None else json.dumps(body, ensure_ascii=False),
        row.get("occurred_at"),
    )


async def _check_overflow() -> None:
    """Alerte (limitée) si des lignes ont été perdues par débordement depuis le dernier contrôle."""
    global _dropped_seen
    lost = _dropped - _dropped_seen
    if lost > 0:
        _dropped_seen = _dropped
        logger.warning("journal: %d ligne(s) perdue(s) (file pleine)", lost)
        await report_failure(f"débordement de la file, {lost} requête(s) perdue(s)")


def _requeue(batch: list) -> None:
    """Remet un lot en tête de file, dans l'ordre ; ce qui dépasse la borne est perdu et compté."""
    global _dropped
    room = max(0, QUEUE_MAX - len(_queue))
    _dropped += max(0, len(batch) - room)
    _queue.extendleft(reversed(batch[:room]))


async def flush_once() -> int:
    """Écrit jusqu'à 200 lignes en un seul lot.

    Panne passagère : le lot revient en file, alerte si elle dure. Autre erreur : lot perdu, alerte.
    """
    global _failing_since
    await _check_overflow()
    batch = []
    while _queue and len(batch) < BATCH_MAX:
        batch.append(_queue.popleft())
    if not batch:
        return 0
    try:
        await db.executemany(_INSERT, [_params(r) for r in batch])
    except TRANSIENT as e:
        now = _now()
        if _failing_since is None:
            _failing_since = now
        _requeue(batch)
        logger.warning("journal: écriture des requêtes retardée: %s: %s", type(e).__name__, e)
        if now - _failing_since >= OUTAGE_ALERT_S:
            await report_failure("base injoignable ou trop lente")
        return 0
    except Exception as e:
        logger.warning("journal: écriture des requêtes impossible: %s: %s", type(e).__name__, e)
        await report_failure("requêtes")
        return 0
    _failing_since = None
    return len(batch)


async def purge_once() -> int:
    try:
        result = await db.execute(
            f"DELETE FROM site_requests WHERE occurred_at < NOW() - INTERVAL '{RETENTION_DAYS} days'")
        return int(str(result).split()[-1])
    except Exception as e:
        logger.warning("journal: purge impossible: %s: %s", type(e).__name__, e)
        await report_failure("purge")
        return 0


async def report_failure(source: str) -> None:
    """Compte l'échec ; alerte au plus une fois par 15 min (tous workers) avec les échecs de ce worker."""
    global _failures, _last_alert
    try:
        _failures += 1
        now = _now()
        if _last_alert is not None and now - _last_alert < ALERT_INTERVAL_S:
            return
        # Chaque worker a sa mémoire : la réservation partagée garde une seule alerte pour tout web-api.
        if not await shared_state.claim("alerts:journal", ALERT_INTERVAL_S):
            return
        count, _failures, _last_alert = _failures, 0, now
        import health_watch  # tardif : évite tout cycle d'import
        when = datetime.now(timezone.utc)
        await health_watch._emit(
            f"🟠 Le journal du site n'est plus écrit ({source}) : {count} échec(s) ou perte(s) "
            "depuis la dernière alerte.",
            "journal",
            fields=[("Service", "web-api"),
                    ("Détecté à", when.astimezone(health_watch.PARIS).strftime("%H:%M")),
                    ("Version", os.getenv("GIT_SHA") or "inconnue")],
            log_files=health_watch.log_paths("web-api.log"), service="web-api",
        )
    except Exception:
        logger.warning("journal: alerte impossible", exc_info=True)


async def journal_loop() -> None:
    """Vide la file toutes les 2 s (ou dès 200 lignes), purge toutes les 24 h."""
    global _wake
    _wake = asyncio.Event()
    next_purge = 0.0
    while True:
        try:
            await asyncio.wait_for(_wake.wait(), timeout=FLUSH_INTERVAL_S)
        except asyncio.TimeoutError:
            pass
        _wake.clear()
        try:
            while await flush_once() == BATCH_MAX:
                pass
            if time.monotonic() >= next_purge:
                await purge_once()
                next_purge = time.monotonic() + PURGE_INTERVAL_S
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("journal: passage en échec", exc_info=True)
