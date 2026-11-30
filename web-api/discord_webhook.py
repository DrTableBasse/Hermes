"""Envoi d'un message dans un salon Discord par webhook (alertes de santé).

``web-api`` n'a pas le jeton du bot : c'est son seul moyen d'écrire dans Discord, y compris quand le
bot est en panne. Sans ``ALERT_WEBHOOK_URL``, rien n'est envoyé. Aucune mention n'est jamais possible.
"""
import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger(__name__)


async def send_webhook(content: str, *, client: Optional[httpx.AsyncClient] = None) -> bool:
    """Vrai si Discord a accepté le message ; ne lève jamais."""
    url = os.getenv("ALERT_WEBHOOK_URL", "").strip()
    if not url:
        logger.warning("Alerte sans webhook configuré : %s", content)
        return False
    body = {"content": content, "allowed_mentions": {"parse": []}}
    try:
        if client is not None:
            response = await client.post(url, json=body)
        else:
            async with httpx.AsyncClient(timeout=5) as own:
                response = await own.post(url, json=body)
        return response.status_code < 300
    except Exception as e:
        logger.warning("Envoi du webhook d'alerte impossible : %s", type(e).__name__)
        return False
