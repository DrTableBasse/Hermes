"""Capture des erreurs journalisées et anti-bruit des alertes (module pur, sans E/S réseau).

Copié à l'identique dans ``web-api/error_reports.py`` : un test du bot vérifie que les deux fichiers
sont identiques. Toute modification se fait des deux côtés.
"""
import logging
import traceback
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Les journaux de l'envoi des alertes : les capter ferait une boucle.
_SENDERS = ("utils.health_alerts", "health_watch", "cogs.system.health_watch", "discord_webhook")
_LOGGERS = ("", "uvicorn", "uvicorn.error")  # les loggers d'uvicorn ne propagent pas jusqu'à la racine

HOUR = 3600
DAY = 86400
HOURLY_MAX = 10
MAX_ATTEMPTS = 20  # envois ratés : environ 5 minutes d'essais


@dataclass
class ErrorEvent:
    signature: str
    summary: str
    trace: str
    attempts: int = 0  # envois déjà ratés


@dataclass
class Decision:
    kind: Optional[str]  # "crash" (ping), "crash_repeat", "crash_overflow" ou None (rien à envoyer)
    count: int


def signature_of(record: logging.LogRecord, root: str) -> str:
    """Ce qui distingue une erreur d'une autre : jamais le message, il contient des identifiants."""
    forced = getattr(record, "signature", None)
    if forced:
        return str(forced)
    base = Path(root)

    def where(filename: str, line) -> str:
        path = Path(filename)
        if "site-packages" not in path.parts and path.is_relative_to(base):
            return f"{path.relative_to(base).as_posix()}:{line}"
        return f"{path.name}:{line}"

    if record.exc_info and record.exc_info[0] is not None:
        frames = traceback.extract_tb(record.exc_info[2])
        ours = [f for f in frames
                if "site-packages" not in Path(f.filename).parts and Path(f.filename).is_relative_to(base)]
        frame = (ours or frames or [None])[-1]
        place = where(frame.filename, frame.lineno) if frame else where(record.pathname, record.lineno)
        return f"{record.exc_info[0].__name__} {place}"
    return f"{record.name} {where(record.pathname, record.lineno)}"


class ErrorCapture(logging.Handler):
    """Dépose chaque ``ERROR`` dans une file bornée, vidée par une tâche du service.

    ``emit`` peut venir d'un autre fil et ne doit ni bloquer ni lever.
    """

    def __init__(self, root: str, maxsize: int = 100):
        super().__init__(level=logging.ERROR)
        self.root = root
        self._events: deque = deque(maxlen=maxsize)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            mark = f"_captured_{id(self)}"
            if getattr(record, mark, False) or record.name in _SENDERS:
                return
            setattr(record, mark, True)  # posée sur plusieurs loggers : une seule capture
            message = record.getMessage()
            if record.name == "discord.client" and message.startswith("Attempting a reconnect"):
                return
            exc = record.exc_info[1] if record.exc_info else None
            summary = getattr(record, "summary", None) or (str(exc) if exc else "") or message
            trace = "".join(traceback.format_exception(*record.exc_info)) if exc else ""
            self._push(ErrorEvent(signature_of(record, self.root),
                                  (str(summary).splitlines() or [""])[0][:2000],
                                  f"{message}\n{trace}"))
        except Exception:
            self.handleError(record)

    def _push(self, event: ErrorEvent) -> None:
        """File pleine : on retire d'abord un doublon, pour qu'une erreur répétée n'efface pas les autres."""
        if len(self._events) == self._events.maxlen:
            seen = set()
            for index, queued in enumerate(self._events):
                if queued.signature in seen or queued.signature == event.signature:
                    del self._events[index]
                    break
                seen.add(queued.signature)
        self._events.append(event)  # que des erreurs distinctes : la plus ancienne tombe

    def requeue(self, events: list) -> None:
        """Remet dans la file les alertes non envoyées, un nombre limité de fois."""
        with self.lock:  # un autre fil peut journaliser pendant que la file est parcourue
            for event in events:
                event.attempts += 1
                if event.attempts <= MAX_ATTEMPTS:
                    self._push(event)

    def drain(self) -> list:
        events = []
        while self._events:
            events.append(self._events.popleft())
        return events


class ReportPolicy:
    """Première occurrence : ping. Ensuite un envoi par heure au plus, un ping par jour au plus."""

    def __init__(self):
        self._sent: dict = {}    # signature -> (dernier envoi, dernier ping)
        self._counts: dict = {}  # signature -> occurrences depuis le dernier envoi
        self._recent: deque = deque()
        self._overflow_at: Optional[float] = None
        self._previous: dict = {}  # signature -> état d'avant le dernier envoi, pour ``undo``

    def decide(self, signature: str, now: float) -> Decision:
        count = self._counts.get(signature, 0) + 1
        self._counts[signature] = count
        last = self._sent.get(signature)
        if last and now - last[0] < HOUR:
            return Decision(None, count)
        while self._recent and now - self._recent[0] >= HOUR:
            self._recent.popleft()
        if len(self._recent) >= HOURLY_MAX:
            if self._overflow_at is not None and now - self._overflow_at < HOUR:
                return Decision(None, count)
            self._overflow_at = now
            return Decision("crash_overflow", count)
        ping = last is None or now - last[1] >= DAY
        self._recent.append(now)
        self._previous[signature] = (last, count)
        self._sent[signature] = (now, now if ping else last[1])
        self._counts.pop(signature)
        if len(self._sent) > 1000:  # signatures oubliées au bout d'un jour
            self._sent = {s: v for s, v in self._sent.items() if now - v[0] < DAY}
            self._counts = {s: c for s, c in self._counts.items() if s in self._sent}
        return Decision("crash" if ping else "crash_repeat", count)


    def undo(self, signature: str) -> None:
        """L'envoi décidé a échoué : comme s'il n'avait pas eu lieu."""
        if signature not in self._previous:
            return
        last, count = self._previous.pop(signature)
        sent = self._sent.pop(signature, None)
        if last:
            self._sent[signature] = last
        if sent and sent[0] in self._recent:
            self._recent.remove(sent[0])
        self._counts[signature] = count - 1  # la nouvelle tentative recompte cette occurrence


def install(capture: ErrorCapture) -> None:
    """Pose la capture ; à rappeler après ``uvicorn.Config``, qui remet ses loggers à zéro."""
    for name in _LOGGERS:
        target = logging.getLogger(name)
        if capture not in target.handlers:
            target.addHandler(capture)
