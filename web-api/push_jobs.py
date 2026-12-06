"""Déclencheurs de notifications push : annonces, cloche, alertes d'administration.

Chaque déclencheur est « au mieux » : il ne lève jamais (un push raté ne bloque ni l'annonce ni
l'alerte). Le choix du membre fait foi : rien n'est envoyé sans ``push_preferences`` correspondante.
"""
import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import database as db
from push_sender import send_to_user

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
BELL_BATCH = 200
BELL_INTERVAL_S = 15


async def _send_all(user_ids, payload: dict) -> int:
    delivered = 0
    for uid in user_ids:
        try:
            delivered += await send_to_user(uid, payload)
        except Exception:
            logger.warning("Push impossible pour un membre", exc_info=True)
    return delivered


async def notify_lfg(post: dict) -> None:
    """Nouvelle annonce : abonnés du jeu qui ont choisi les annonces, auteur exclu."""
    try:
        game = await db.fetchrow("SELECT name FROM site_games WHERE key = $1", post["game_key"])
        name = (game or {}).get("name") or post["game_key"]
        rows = await db.fetch(
            """SELECT p.user_id FROM push_preferences p
                WHERE p.lfg AND $1 = ANY(p.lfg_games) AND p.user_id <> $2
                  AND EXISTS (SELECT 1 FROM push_subscriptions s WHERE s.user_id = p.user_id)""",
            post["game_key"], post["user_id"],
        )
        when = datetime.fromisoformat(post["starts_at"]).astimezone(PARIS).strftime("%H:%M")
        places = post["slots"]
        await _send_all(
            [r["user_id"] for r in rows],
            {"title": f"Nouvelle partie : {name}",
             "body": f"{post['username']} lance une partie à {when} ({places} place{'s' if places > 1 else ''})",
             "url": "/jouer"},
        )
    except Exception:
        logger.warning("Notification d'annonce impossible", exc_info=True)


async def poll_bell_once() -> int:
    """Pousse les notifications de la cloche plus récentes que le curseur ; renvoie le nombre poussé.

    Au premier passage, le curseur est posé sur la dernière ligne existante : aucun historique n'est
    envoyé. Le curseur avance même si personne n'est abonné.
    """
    cursor = await db.fetchval("SELECT value FROM push_state WHERE key = 'bell'")
    if cursor is None:
        cursor = await db.fetchval("SELECT MAX(id) FROM user_notifications") or 0
        await _save_cursor(cursor)
        return 0
    rows = await db.fetch(
        """SELECT n.id, n.user_id, n.title, n.description, n.type, n.related_id
             FROM user_notifications n
             JOIN push_preferences p ON p.user_id = n.user_id AND p.bell
            WHERE n.id > $1 ORDER BY n.id LIMIT $2""",
        cursor, BELL_BATCH,
    )
    pushed = 0
    for r in rows:
        url = (f"/tickets/{int(r['related_id'])}" if r.get("type") == "ticket_reply" and r.get("related_id")
               else f"/evenements/{int(r['related_id'])}" if r.get("type") == "community_event" and r.get("related_id")
               else "/boutique" if r.get("type") == "voice_room" else "/profil")
        await _send_all([r["user_id"]], {"title": r["title"], "body": r["description"] or "", "url": url})
        pushed += 1
    if rows:
        await _save_cursor(rows[-1]["id"])
    else:
        latest = await db.fetchval("SELECT MAX(id) FROM user_notifications") or 0
        if latest > cursor:
            await _save_cursor(latest)
    return pushed


async def _save_cursor(value: int) -> None:
    await db.execute(
        """INSERT INTO push_state (key, value) VALUES ($1, $2)
           ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""",
        "bell", value,
    )


async def notify_admins(title: str, body: str) -> None:
    """Alerte détectée par web-api : administrateurs abonnés aux alertes seulement."""
    try:
        rows = await db.fetch(
            """SELECT p.user_id FROM push_preferences p
                 JOIN "user" u ON u."discordId" = p.user_id::text
                WHERE p.alerts AND u."isAdmin"
                  AND EXISTS (SELECT 1 FROM push_subscriptions s WHERE s.user_id = p.user_id)""",
        )
        await _send_all([r["user_id"] for r in rows], {"title": title, "body": body, "url": "/admin"})
    except Exception:
        logger.warning("Notification d'alerte impossible", exc_info=True)


async def bell_loop(interval: float = BELL_INTERVAL_S) -> None:
    """Boucle de fond (démarrage de web-api) ; ne s'arrête que si on l'annule."""
    while True:
        try:
            await poll_bell_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Relevé des notifications de la cloche impossible", exc_info=True)
        await asyncio.sleep(interval)
