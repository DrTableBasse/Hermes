"""Alertes : nettoyage des secrets, logs joints, embed et mention.

Copié à l'identique dans ``web-api/alert_format.py`` : un test du bot vérifie que les deux fichiers sont
identiques. Toute modification se fait des deux côtés. Stdlib seulement, aucun import interne.

Règle d'or : rien de sensible ne part sur Discord. On **nettoie d'abord, on tronque ensuite** (un
secret coupé par la troncature laisserait un fragment), et si le nettoyage échoue on n'envoie pas
les logs (``prepare_logs`` renvoie ``None``).
"""
import logging
import logging.handlers
import os
import re
from datetime import datetime, timezone
from typing import Mapping, Optional, Sequence
from urllib.parse import quote, quote_plus
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
MASK = "[masqué]"

SENSITIVE_ENV = (
    "DISCORD_TOKEN", "BOT_API_TOKEN", "BETTER_AUTH_SECRET", "PG_PASSWORD", "PGPASSWORD",
    "ALERT_WEBHOOK_URL", "DISCORD_CLIENT_SECRET", "VAPID_PRIVATE_KEY",
)

# kind -> (couleur de l'embed, pinguer l'utilisateur d'alerte ?)
KIND_STYLE = {
    "bot_down": (0xE74C3C, True),
    "bot_still_down": (0xE74C3C, True),
    "bot_recovered": (0x2ECC71, False),
    "web_api_down": (0xE74C3C, True),
    "web_api_still_down": (0xE74C3C, True),
    "web_api_recovered": (0x2ECC71, False),
    "errors": (0xE67E22, True),
    "api_errors": (0xE67E22, True),
    "backup_failed": (0xE74C3C, True),
    "backup_stale": (0xE67E22, True),
    "backup_ok": (0x2ECC71, False),
}

# --- Nettoyage -------------------------------------------------------------------------

_WEBHOOK = re.compile(r"https?://(?:[\w-]+\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/[\w-]+")
_DISCORD_TOKEN = re.compile(r"\b[MNO][\w-]{23,27}\.[\w-]{6,7}\.[\w-]{27,}")
_HEADER = re.compile(r"(?im)^(\s*(?:proxy-)?(?:authorization|cookie|set-cookie)\s*:\s*).*$")
_BEARER = re.compile(r"(?i)\bbearer\s+[\w.~+/=-]+")
_URL_CREDS = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^\s/@:]+:[^\s/@]*@")
_KEY_VALUE = re.compile(
    r"(?i)([\w.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|session)[\w.-]*[\"']?\s*[=:]\s*[\"']?)"
    r"([^\s\"',;&}]+)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IPV4 = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.]*\d)")
_IPV6_FULL = re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{1,4}:){4,7}[0-9a-fA-F]{1,4}(?![\w:])")
_IPV6_SHORT = re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{1,4}:)+:(?:[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4})*)?(?![\w:])")


def _mask_ipv4(m: "re.Match[str]") -> str:
    a, b, c, d = (int(g) for g in m.groups())
    if max(a, b, c, d) > 255:
        return m.group(0)
    private = a in (10, 127) or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168) or (a == 169 and b == 254)
    return m.group(0) if private else "[ip masquée]"


def _mask_ipv6(m: "re.Match[str]") -> str:
    return m.group(0) if m.group(0).lower().startswith(("fe80", "fc", "fd")) else "[ip masquée]"


def redact(text: str, env: Optional[Mapping[str, str]] = None) -> str:
    """Retire secrets, e-mails et IP publiques. Les identifiants Discord et les IP privées restent."""
    env = os.environ if env is None else env
    for name in SENSITIVE_ENV:
        value = env.get(name) or ""
        if len(value) >= 6:
            for form in {value, quote(value, safe=""), quote_plus(value)}:
                text = text.replace(form, MASK)
    text = _WEBHOOK.sub("[webhook masqué]", text)
    text = _DISCORD_TOKEN.sub("[jeton masqué]", text)
    text = _HEADER.sub(lambda m: m.group(1) + MASK, text)
    text = _BEARER.sub("Bearer " + MASK, text)
    text = _URL_CREDS.sub(lambda m: m.group(1) + MASK + "@", text)
    text = _KEY_VALUE.sub(lambda m: m.group(1) + MASK, text)
    text = _EMAIL.sub("[email masqué]", text)
    text = _IPV4.sub(_mask_ipv4, text)
    text = _IPV6_FULL.sub(_mask_ipv6, text)
    text = _IPV6_SHORT.sub(_mask_ipv6, text)
    return text


# --- Extraction des logs -----------------------------------------------------------------

def tail_lines(text: str, n: int = 300, max_bytes: int = 262144, max_line: int = 2000) -> str:
    """Les ``n`` dernières lignes (tronquées à ``max_line``), le tout sous ``max_bytes``."""
    lines = [line[:max_line] for line in text.splitlines()][-n:]
    while lines and len(("\n".join(lines) + "\n").encode("utf-8")) > max_bytes:
        lines.pop(0)
    return "\n".join(lines) + "\n" if lines else ""


def read_tail(path: str, max_bytes: int = 262144) -> str:
    """Derniers octets d'un fichier ; la première ligne, peut-être coupée, est jetée. ``""`` si illisible."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            if size > max_bytes:
                f.seek(size - max_bytes)
                data = f.read()
                cut = data.find(b"\n")
                data = data[cut + 1:] if cut >= 0 else b""
            else:
                f.seek(0)
                data = f.read()
    except OSError:
        return ""
    return data.decode("utf-8", errors="replace")


def prepare_logs(paths: Sequence[str], env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Texte du fichier joint : fichiers nettoyés **puis** tronqués, chacun sous son entête.

    ``""`` si aucun fichier n'est lisible ; ``None`` si le nettoyage échoue (rien ne doit partir).
    """
    pieces = [(os.path.basename(p), read_tail(p)) for p in paths]
    pieces = [(name, text) for name, text in pieces if text.strip()]
    if not pieces:
        return ""
    try:
        share = max(1, 300 // len(pieces))
        parts = [f"===== {name} =====\n" + tail_lines(redact(text, env), n=share, max_bytes=262144 // len(pieces))
                 for name, text in pieces]
        return "\n".join(parts)
    except Exception:
        return None


def log_filename(service: str, now: datetime) -> str:
    return f"logs-{service}-{now.astimezone(PARIS).strftime('%Y%m%d-%H%M')}.txt"


# --- Embed et mention --------------------------------------------------------------------

def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _safe(text: str) -> str:
    try:
        return redact(text)
    except Exception:
        return "[masqué : nettoyage impossible]"


def build_embed(title: str, description: str, color: int, fields: Sequence[tuple],
                now: datetime, logs_omitted: bool = False) -> dict:
    """Embed Discord (dict) : tout texte est nettoyé et borné aux limites de Discord."""
    items = list(fields)[: 24 if logs_omitted else 25]
    if logs_omitted:
        items.append(("Logs", "omis (échec du nettoyage)"))
    return {
        "title": _clip(_safe(title), 256),
        "description": _clip(_safe(description), 4096),
        "color": color,
        "fields": [
            {"name": _clip(_safe(str(n)), 256) or "—", "value": _clip(_safe(str(v)), 1024) or "—", "inline": True}
            for n, v in items
        ],
        "timestamp": now.astimezone(timezone.utc).isoformat(),
        "footer": {"text": "Hermes"},
    }


def mention_for(kind: str, user_id: Optional[str]) -> tuple:
    """``(contenu, allowed_mentions)`` : seul l'identifiant configuré peut être mentionné, et seulement
    pour les alertes graves ; sinon aucune mention."""
    uid = str(user_id or "").strip()
    _, ping = KIND_STYLE.get(kind, (0, False))
    if ping and re.fullmatch(r"\d{15,25}", uid):
        return f"<@{uid}>", {"parse": [], "users": [uid]}
    return "", {"parse": []}
