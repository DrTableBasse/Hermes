"""Clés Twitch et YouTube : saisies sur le site par un administrateur, chiffrées dans ``bot_settings``.

La clé de chiffrement est dérivée de ``SECRETS_KEY`` (à défaut, de ``BOT_API_TOKEN``) : si elle change, les clés sont
à ressaisir. Une clé chiffrée avant l'arrivée de ``SECRETS_KEY`` est rechiffrée à la première lecture. Un secret ne
sort jamais d'ici que vers la plateforme concernée.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re

from nacl.exceptions import CryptoError
from nacl.secret import SecretBox

from config import BOT_API_TOKEN, SECRETS_KEY
from utils.database import db_manager

logger = logging.getLogger(__name__)

TWITCH, YOUTUBE = "twitch_credentials", "youtube_api_key"
_FORMAT = re.compile(r"^[A-Za-z0-9]{10,200}$")
_YOUTUBE_FORMAT = re.compile(r"^[\w-]{20,200}$")


def _boxes() -> list[SecretBox]:
    """La première chiffre ; les suivantes ne servent qu'à relire d'anciennes valeurs."""
    materials = [f"hermes-secrets:{SECRETS_KEY}"] if SECRETS_KEY else []
    if BOT_API_TOKEN:
        materials.append(f"hermes-twitch:{BOT_API_TOKEN}")
    return [SecretBox(hashlib.sha256(m.encode()).digest()) for m in materials]


def _seal(data: dict) -> str:
    return base64.b64encode(_boxes()[0].encrypt(json.dumps(data).encode())).decode()


async def _stored(key: str) -> tuple[dict, object] | None:
    row = await db_manager.fetchrow("SELECT value, updated_at FROM bot_settings WHERE key = $1", key)
    boxes = _boxes()
    if not row or not boxes:
        return None
    for index, box in enumerate(boxes):
        try:
            data = json.loads(box.decrypt(base64.b64decode(row["value"])))
        except (CryptoError, ValueError, TypeError):
            continue
        if index:
            # Seulement si la valeur n'a pas changé entre-temps ; la date de saisie est conservée.
            await db_manager.execute("UPDATE bot_settings SET value = $2 WHERE key = $1 AND value = $3",
                                     key, _seal(data), row["value"])
        return data, row["updated_at"]
    logger.warning("Clé %s illisible (SECRETS_KEY ou BOT_API_TOKEN changé ?) : à ressaisir sur le site", key)
    return None


async def migrate() -> None:
    """Rechiffre au démarrage les clés encore protégées par l'ancienne dérivation."""
    for key in (TWITCH, YOUTUBE):
        await _stored(key)


async def _store(key: str, data: dict, user_id: int) -> None:
    await db_manager.execute(
        "INSERT INTO bot_settings (key, value, updated_by, updated_at) VALUES ($1, $2, $3, NOW()) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = NOW()",
        key, _seal(data), user_id)


async def _delete(key: str) -> None:
    await db_manager.execute("DELETE FROM bot_settings WHERE key = $1", key)


def _verdict(status_code: int) -> str:
    if status_code == 200:
        return "ok"
    return "refused" if 400 <= status_code < 500 and status_code != 429 else "unreachable"


# ── Twitch ───────────────────────────────────────────────────────────────────

async def twitch() -> tuple[str, str] | None:
    """``(ID client, secret)``, ou ``None``."""
    stored = await _stored(TWITCH)
    return (stored[0]["id"], stored[0]["secret"]) if stored else None


async def twitch_status() -> dict:
    """Ce que le site a le droit de voir."""
    stored = await _stored(TWITCH)
    return {"configured": bool(stored), "client_id": stored[0]["id"] if stored else None,
            "updated_at": stored[1].isoformat() if stored else None}


async def save_twitch(client_id: str, secret: str, user_id: int) -> str:
    """``ok``, ``invalid``, ``refused`` (Twitch n'en veut pas) ou ``unreachable``. Rien n'est écrit hors ``ok``."""
    from utils import live_alerts as live

    client_id, secret = client_id.strip(), secret.strip()
    if not _boxes() or not _FORMAT.match(client_id) or not _FORMAT.match(secret):
        return "invalid"
    status_code, _ = await live._request("POST", "https://id.twitch.tv/oauth2/token", data={
        "client_id": client_id, "client_secret": secret, "grant_type": "client_credentials"})
    result = _verdict(status_code)
    if result == "ok":
        await _store(TWITCH, {"id": client_id, "secret": secret}, user_id)
        live.forget_token()
    return result


async def clear_twitch() -> None:
    from utils import live_alerts as live

    await _delete(TWITCH)
    live.forget_token()


# ── YouTube (facultative : sert seulement à résoudre un @pseudo) ─────────────

async def youtube() -> str | None:
    stored = await _stored(YOUTUBE)
    return stored[0]["key"] if stored else None


async def youtube_status() -> dict:
    stored = await _stored(YOUTUBE)
    return {"configured": bool(stored), "updated_at": stored[1].isoformat() if stored else None}


async def save_youtube(api_key: str, user_id: int) -> str:
    from utils import live_alerts as live

    api_key = api_key.strip()
    if not _boxes() or not _YOUTUBE_FORMAT.match(api_key):
        return "invalid"
    # La clé part en en-tête : jamais dans une adresse qui pourrait finir dans un journal.
    status_code, _ = await live._request("GET", "https://www.googleapis.com/youtube/v3/channels",
                                         params={"part": "id", "forHandle": "@youtube"},
                                         headers={"X-Goog-Api-Key": api_key})
    result = _verdict(status_code)
    if result == "ok":
        await _store(YOUTUBE, {"key": api_key}, user_id)
    return result


async def clear_youtube() -> None:
    await _delete(YOUTUBE)
