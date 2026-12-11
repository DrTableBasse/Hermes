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
    "ALERT_WEBHOOK_URL", "DISCORD_CLIENT_SECRET", "VAPID_PRIVATE_KEY", "SECRETS_KEY",
    "BLAGUES_API_TOKEN", "JWT_SECRET", "AUTHENTIK_CLIENT_SECRET",
)

# kind -> (couleur de l'embed, pinguer l'utilisateur d'alerte ?)
KIND_STYLE = {
    "bot_down": (0xE74C3C, True),
    "bot_still_down": (0xE74C3C, True),
    "bot_recovered": (0x2ECC71, False),
    "web_api_down": (0xE74C3C, True),
    "web_api_still_down": (0xE74C3C, True),
    "web_api_recovered": (0x2ECC71, False),
    "crash": (0xE74C3C, True),
    "crash_repeat": (0xE67E22, False),
    "crash_overflow": (0xE67E22, True),
    "journal": (0xE67E22, True),
    "rgpd_purge": (0xE67E22, False),
    "backup_failed": (0xE74C3C, True),
    "backup_stale": (0xE67E22, True),
    "backup_ok": (0x2ECC71, False),
}

# --- Nettoyage -------------------------------------------------------------------------

_WEBHOOK = re.compile(r"https?://(?:[\w-]+\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/[\w-]+")
_DISCORD_TOKEN = re.compile(r"\b[MNO][\w-]{23,27}\.[\w-]{6,7}\.[\w-]{27,}")
_HEADER = re.compile(r"(?im)^([ \t]*(?:proxy-)?(?:authorization|cookie|set-cookie)[ \t]*:[ \t]*).*$")
_BEARER = re.compile(r"(?i)\bbearer\s+[\w.~+/=-]+")
_URL_CREDS = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]{0,30}://)[^\s/@:]+:[^\s/@]*@")
_KEY_VALUE = re.compile(
    r"(?i)([\w.-]{0,40}(?:password|passwd|pwd|secret|token|api[_-]?key|session)[\w.-]{0,40}[\"']?\s{0,5}[=:]\s{0,5}[\"']?)"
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


def redact_secrets(text: str, env: Optional[Mapping[str, str]] = None) -> str:
    """Retire les secrets seuls : c'est ce qui s'applique à tout ce qui est écrit dans les logs."""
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
    return _KEY_VALUE.sub(lambda m: m.group(1) + MASK, text)


def redact(text: str, env: Optional[Mapping[str, str]] = None) -> str:
    """Retire secrets, e-mails et IP publiques. Les identifiants Discord et les IP privées restent."""
    text = redact_secrets(text, env)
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


def log_bytes(text: str) -> bytes:
    """Fichier joint : la marque UTF-8 évite que Discord l'affiche en ISO-8859-1."""
    return text.encode("utf-8-sig")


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
    built = [
        {"name": _clip(_safe(str(n)), 256) or "—", "value": _clip(_safe(str(v)), 1024) or "—", "inline": True}
        for n, v in items
    ]
    if logs_omitted:  # texte fixe de notre cru : rien à nettoyer, et il doit survivre à un nettoyage cassé
        built.append({"name": "Logs", "value": "omis (échec du nettoyage)", "inline": True})
    return {
        "title": _clip(_safe(title), 256),
        "description": _clip(_safe(description), 4096),
        "color": color,
        "fields": built,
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


# --- Logs fichier (volume partagé entre bot, web-api et backup) ---------------------------------

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


class _NoHealthProbes(logging.Filter):
    """Écarte les sondes ``GET /health`` d'uvicorn : toutes les 15 s, elles noieraient le fichier."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.name == "uvicorn.access" and "GET /health" in record.getMessage())


class _SecretFreeFormatter(logging.Formatter):
    """Masque les secrets de la ligne finale, trace comprise ; si le masquage échoue, rien n'est écrit.

    Enveloppe le formateur d'origine : celui d'uvicorn calcule ses propres champs.
    """

    def __init__(self, inner: logging.Formatter) -> None:
        super().__init__()
        self._inner = inner

    def format(self, record: logging.LogRecord) -> str:
        line = self._inner.format(record)
        try:
            return redact_secrets(line)
        except Exception:
            return f"{record.levelname} {record.name}: [ligne omise : nettoyage impossible]"


# Ces bibliothèques journalisent en INFO l'adresse complète des requêtes, jeton de webhook compris.
_QUIET_LOGGERS = ("httpx", "httpcore")


def secure_uvicorn_logging() -> None:
    """Masque les sorties d'uvicorn et les écrit dans le fichier. Idempotent.

    À rappeler après ``uvicorn.Config``, qui remet ses loggers à zéro avec ses propres handlers.
    """
    files = [h for h in logging.getLogger().handlers if (h.get_name() or "").startswith("alert-file:")]
    for logger_name in _UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(logger_name)
        for h in uvicorn_logger.handlers:
            if not isinstance(h.formatter, _SecretFreeFormatter):
                h.setFormatter(_SecretFreeFormatter(h.formatter or logging.Formatter()))
        if not uvicorn_logger.propagate:
            for h in files:
                uvicorn_logger.addHandler(h)  # sans effet s'il y est déjà


def setup_file_logging(service: str, directory: Optional[str] = None) -> Optional[str]:
    """Écrit les logs du service dans ``<dossier>/<service>.log`` (5 Mo × 3) et renvoie le chemin.

    ``directory`` vaut ``LOG_DIR`` par défaut ; sans dossier configuré ou s'il n'est pas inscriptible,
    renvoie ``None`` sans lever (l'alerte partira sans fichier). Idempotent. Le handler est posé sur le
    logger racine et sur ceux d'uvicorn (qui ne propagent pas). Si le logger racine n'avait aucun
    handler, une sortie console (avertissements et plus) remplace celle que Python donnait par défaut.
    """
    directory = directory or os.getenv("LOG_DIR")
    if not directory:
        return None
    path = os.path.join(directory, f"{service}.log")
    name = f"alert-file:{path}"
    root = logging.getLogger()
    if any(h.get_name() == name for h in root.handlers):
        return path
    try:
        os.makedirs(directory, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=3,
                                                       encoding="utf-8")
    except OSError as e:
        logging.getLogger(__name__).warning("Logs fichier désactivés (%s) : %s", directory, type(e).__name__)
        return None
    handler.set_name(name)
    handler.setLevel(logging.INFO)
    handler.setFormatter(_SecretFreeFormatter(logging.Formatter(_LOG_FORMAT)))
    handler.addFilter(_NoHealthProbes())
    if not root.handlers:
        console = logging.StreamHandler()
        console.set_name("alert-console")
        console.setLevel(logging.WARNING)
        console.setFormatter(_SecretFreeFormatter(logging.Formatter(_LOG_FORMAT)))
        root.addHandler(console)
    if root.getEffectiveLevel() > logging.INFO:
        root.setLevel(logging.INFO)
    root.addHandler(handler)
    for logger_name in _QUIET_LOGGERS:
        logging.getLogger(logger_name).setLevel(logging.WARNING)
    secure_uvicorn_logging()
    return path
