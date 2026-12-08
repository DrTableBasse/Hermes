"""Passage quotidien de la purge RGPD (04:30, heure de Paris) dans le lifespan de web-api.

Design : ``docs/superpowers/specs/2026-12-08-purge-rgpd-design.md`` § 7. ``RGPD_PURGE`` : ``essai`` (défaut,
n'efface rien), ``actif`` (efface), toute autre valeur : rien. Le rapport (``audit_events``) et l'alerte ne
contiennent que des nombres, jamais un identifiant ni un pseudo.
"""
import asyncio
import json
import logging
import os
from datetime import datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import database
from rgpd import purge
from rgpd.purge import Report

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
RUN_AT = time(4, 30)
ALERT_AFTER_DAYS = 3        # bot injoignable ce nombre de passages de suite : alerte (puis tous les 3 jours)

_bot_failures = 0           # passages consécutifs arrêtés faute de bot


def next_run(now: datetime) -> datetime:
    """Prochain 04:30 heure de Paris, strictement après ``now`` (aware)."""
    local = now.astimezone(PARIS)
    candidate = datetime.combine(local.date(), RUN_AT, tzinfo=PARIS)
    if candidate <= local:
        candidate = datetime.combine(local.date() + timedelta(days=1), RUN_AT, tzinfo=PARIS)
    return candidate


def mode() -> Optional[str]:
    """``essai`` | ``actif`` ; ``None`` pour toute autre valeur (la boucle ne fait rien)."""
    value = os.getenv("RGPD_PURGE", "essai").strip().lower()
    return value if value in ("essai", "actif") else None


async def _alert(text: str, failures: int, label: str = "Passages en échec de suite") -> None:
    """Alerte dans le salon d'alertes, sans ping (kind ``rgpd_purge``) ; ne lève jamais."""
    try:
        import health_watch  # tardif : évite tout cycle d'import
        when = datetime.now(timezone.utc)
        await health_watch._emit(
            text, "rgpd_purge",
            fields=[("Service", "web-api"),
                    ("Détecté à", when.astimezone(health_watch.PARIS).strftime("%H:%M")),
                    (label, str(failures)),
                    ("Version", os.getenv("GIT_SHA") or "inconnue")],
            log_files=health_watch.log_paths("web-api.log"), service="web-api")
    except Exception:
        logger.warning("Purge RGPD : alerte impossible", exc_info=True)


async def _write_report(report: Report) -> None:
    details = {"etape1": report.stage1, "etape2": report.stage2, "sautes": len(report.skipped)}
    await database.execute(
        "INSERT INTO audit_events (kind, action, source, details, success) "
        "VALUES ('rgpd', 'purge', 'site', $1::jsonb, TRUE)", json.dumps(details))


async def run_and_report(now: datetime) -> Report:
    """Un passage : selon ``RGPD_PURGE``, rapport (mode actif) et alerte si le bot manque trois jours de suite."""
    global _bot_failures
    chosen = mode()
    if chosen is None:
        logger.warning("Purge RGPD : RGPD_PURGE a une valeur inconnue, rien n'est fait")
        return Report()
    try:
        report = await purge.run_once(now, apply=chosen == "actif")
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Purge RGPD : le passage a échoué")
        await _alert("🟠 La purge RGPD a échoué : consulter les journaux de web-api.", 1)
        return Report(aborted="erreur")
    logger.info("Purge RGPD (%s) : étape 1 = %d, étape 2 = %d, sautés = %d%s", chosen, report.stage1, report.stage2,
                len(report.skipped), f", interrompu ({report.aborted})" if report.aborted else "")
    if report.aborted in ("bot", "battement"):
        _bot_failures += 1
        if _bot_failures % ALERT_AFTER_DAYS == 0:
            await _alert(f"🟠 La purge RGPD n'a pas pu tourner depuis {_bot_failures} jours : le bot ne répond pas.",
                         _bot_failures)
        return report
    _bot_failures = 0
    errors = sum(1 for _, reason in report.skipped if reason == "erreur")
    if errors:  # une alerte au plus par passage, le nombre seulement (le détail est dans web-api.log)
        await _alert(f"🟠 La purge RGPD a rencontré {errors} erreur(s) sur des membres : "
                     "consulter les journaux de web-api.", errors, label="Membres en erreur")
    if chosen == "actif" and report.aborted is None:
        try:
            await _write_report(report)
        except Exception:
            logger.warning("Purge RGPD : rapport non écrit", exc_info=True)
    return report


def _now() -> datetime:
    return datetime.now(timezone.utc)


_sleep = asyncio.sleep   # remplaçable par les tests


async def purge_loop() -> None:
    """Boucle de fond : dort jusqu'au prochain 04:30 (Paris), lance un passage, recommence.

    ``asyncio.sleep`` est monotone et ``next_run`` suit l'horloge murale : un réveil un peu trop tôt reboucle
    (``now < cible``) ; un seul passage par jour de Paris, même si l'horloge saute."""
    last_day = None
    while True:
        now = _now()
        target = next_run(now)
        await _sleep(max((target - now).total_seconds(), 1))
        now = _now()
        day = now.astimezone(PARIS).date()
        if now < target or day == last_day:
            continue
        last_day = day
        try:
            await run_and_report(now)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Purge RGPD : passage en échec", exc_info=True)
