"""Envoi d'un message dans un salon Discord par webhook (alertes de santé).

``web-api`` n'a pas le jeton du bot : c'est son seul moyen d'écrire dans Discord, y compris quand le
bot est en panne. Sans ``ALERT_WEBHOOK_URL``, rien n'est envoyé. Sans ``kind``, aucune mention n'est
jamais possible ; avec ``kind``, seul ``ALERT_PING_USER_ID`` peut être mentionné, et seulement pour
les alertes graves (voir ``alert_format.mention_for``). L'URL du webhook n'est jamais journalisée.
"""
import json
import logging
import os
from typing import Optional

import httpx

import bot_client
from alert_format import mention_for

logger = logging.getLogger(__name__)


async def send_webhook(content: str = "", *, client: Optional[httpx.AsyncClient] = None,
                       embed: Optional[dict] = None, file: Optional[tuple] = None,
                       kind: Optional[str] = None) -> bool:
    """Vrai si Discord a accepté le message ; ne lève jamais.

    ``embed`` : un embed Discord (dict). ``file`` : ``(nom, octets)`` joint en ``multipart/form-data``.
    ``kind`` : type d'alerte, qui décide du ping.
    """
    url = os.getenv("ALERT_WEBHOOK_URL", "").strip()
    if not url:
        logger.warning("Alerte sans webhook configuré : %s", content or (embed or {}).get("title", ""))
        return False
    allowed = {"parse": []}
    if kind:
        mention, allowed = mention_for(kind, os.getenv("ALERT_PING_USER_ID"))
        if mention:
            content = f"{mention} {content}".strip()
    body = {"content": content, "allowed_mentions": allowed}
    if embed:
        body["embeds"] = [embed]

    async def post(c: httpx.AsyncClient) -> httpx.Response:
        if file:
            return await c.post(url, data={"payload_json": json.dumps(body)},
                                files={"files[0]": (file[0], file[1], "text/plain")})
        return await c.post(url, json=body)

    try:
        if client is not None:
            response = await post(client)
        else:
            # Contexte SSL partagé (vérifie le certificat de Discord) : pas de rechargement bloquant par alerte.
            async with httpx.AsyncClient(timeout=10, verify=bot_client.SSL_CONTEXT) as own:
                response = await post(own)
        return response.status_code < 300
    except Exception as e:
        logger.warning("Envoi du webhook d'alerte impossible : %s", type(e).__name__)
        return False
