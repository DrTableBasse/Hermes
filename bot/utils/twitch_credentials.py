"""Clés de l'application Twitch : saisies sur le site (chiffrées dans ``bot_settings``), sinon lues dans le .env.

La clé de chiffrement est dérivée de ``BOT_API_TOKEN`` : s'il change, les clés sont à ressaisir. Le secret ne sort
jamais d'ici que vers Twitch.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re

from nacl.exceptions import CryptoError
from nacl.secret import SecretBox

from config import BOT_API_TOKEN
from utils.database import db_manager

logger = logging.getLogger(__name__)

KEY = "twitch_credentials"
_FORMAT = re.compile(r"^[A-Za-z0-9]{10,200}$")


def _box() -> SecretBox:
    return SecretBox(hashlib.sha256(f"hermes-twitch:{BOT_API_TOKEN}".encode()).digest())


async def _stored() -> tuple[str, str, object] | None:
    row = await db_manager.fetchrow("SELECT value, updated_at FROM bot_settings WHERE key = $1", KEY)
    if not row or not BOT_API_TOKEN:
        return None
    try:
        data = json.loads(_box().decrypt(base64.b64decode(row["value"])))
        return data["id"], data["secret"], row["updated_at"]
    except (CryptoError, ValueError, KeyError, TypeError):
        logger.warning("Clés Twitch illisibles (BOT_API_TOKEN changé ?) : à ressaisir sur le site")
        return None


def _from_env() -> tuple[str, str] | None:
    client_id, secret = os.getenv("TWITCH_CLIENT_ID"), os.getenv("TWITCH_CLIENT_SECRET")
    return (client_id, secret) if client_id and secret else None


async def current() -> tuple[str, str] | None:
    """``(ID client, secret)`` à utiliser : le site l'emporte sur le .env."""
    stored = await _stored()
    return stored[:2] if stored else _from_env()


async def status() -> dict:
    """Ce que le site a le droit de voir."""
    stored = await _stored()
    if stored:
        return {"source": "site", "client_id": stored[0], "updated_at": stored[2].isoformat()}
    env = _from_env()
    return {"source": "env" if env else None, "client_id": env[0] if env else None, "updated_at": None}


async def save(client_id: str, secret: str, user_id: int) -> str:
    """``ok``, ``invalid``, ``refused`` (Twitch n'en veut pas) ou ``unreachable``. Rien n'est écrit hors ``ok``."""
    from utils import live_alerts as live

    client_id, secret = client_id.strip(), secret.strip()
    if not BOT_API_TOKEN or not _FORMAT.match(client_id) or not _FORMAT.match(secret):
        return "invalid"
    status_code, _ = await live._request("POST", "https://id.twitch.tv/oauth2/token", data={
        "client_id": client_id, "client_secret": secret, "grant_type": "client_credentials"})
    if status_code != 200:
        return "refused" if 400 <= status_code < 500 and status_code != 429 else "unreachable"
    sealed = _box().encrypt(json.dumps({"id": client_id, "secret": secret}).encode())
    await db_manager.execute(
        "INSERT INTO bot_settings (key, value, updated_by, updated_at) VALUES ($1, $2, $3, NOW()) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = NOW()",
        KEY, base64.b64encode(sealed).decode(), user_id)
    live.forget_token()
    return "ok"


async def clear() -> None:
    from utils import live_alerts as live

    await db_manager.execute("DELETE FROM bot_settings WHERE key = $1", KEY)
    live.forget_token()
