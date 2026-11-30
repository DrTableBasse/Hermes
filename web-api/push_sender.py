"""Envoi d'une notification Web Push à tous les appareils d'un membre.

Aucune exception ne remonte : un push raté ne doit jamais faire échouer l'action qui l'a déclenché
(annonce créée, alerte émise). Un abonnement que le service de push déclare expiré (404 ou 410) est
supprimé ; toute autre erreur est temporaire et l'abonnement est conservé.
"""
import asyncio
import json
import logging
import os

from pywebpush import WebPushException, webpush

import database as db

logger = logging.getLogger(__name__)

_webpush = webpush  # remplaçable dans les tests
EXPIRED = (404, 410)


def clean_payload(payload: dict) -> dict:
    """Titre, texte et lien relatif du site : rien d'autre ne part chez le navigateur du membre."""
    url = str(payload.get("url") or "/")
    if not url.startswith("/") or url.startswith("//"):
        url = "/"
    return {
        "title": str(payload.get("title") or "")[:100],
        "body": str(payload.get("body") or "")[:200],
        "url": url,
    }


async def send_to_user(user_id: int, payload: dict) -> int:
    """Envoie ``payload`` à chaque appareil du membre ; renvoie le nombre de livraisons."""
    private_key = os.getenv("VAPID_PRIVATE_KEY", "")
    if not private_key:
        return 0
    try:
        subs = await db.fetch(
            "SELECT id, endpoint, p256dh, auth FROM push_subscriptions WHERE user_id = $1", user_id)
    except Exception:
        logger.warning("Lecture des abonnements push impossible", exc_info=True)
        return 0
    data = json.dumps(clean_payload(payload))
    claims = {"sub": os.getenv("VAPID_SUBJECT", "mailto:admin@localhost")}
    delivered = 0
    for sub in subs:
        info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
        try:
            await asyncio.to_thread(_webpush, info, data, vapid_private_key=private_key,
                                    vapid_claims=dict(claims), ttl=3600)
            delivered += 1
        except WebPushException as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status in EXPIRED:
                await _forget(sub["id"])
            else:
                logger.warning("Push refusé (statut %s)", status)
        except Exception:
            logger.warning("Push impossible vers un appareil", exc_info=True)
    return delivered


async def _forget(subscription_id: int) -> None:
    try:
        await db.execute("DELETE FROM push_subscriptions WHERE id = $1", subscription_id)
    except Exception:
        logger.warning("Suppression d'un abonnement expiré impossible", exc_info=True)
