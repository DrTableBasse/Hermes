"""Règles pures de l'automod : aucune dépendance à Discord ni à la base."""
from __future__ import annotations

import re
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, fields
from typing import Any, Callable, Mapping, Optional

DEFAULT_MUTE_ROLE_ID = 777129457227923456

_TUPLE_FIELDS = ("blocked_words", "invite_whitelist", "exempt_channel_ids", "exempt_role_ids",
                 "audit_excluded_category_ids")
_INVITE_RE = re.compile(r"(?:discord\.gg|discord(?:app)?\.com/invite)/([A-Za-z0-9-]+)", re.IGNORECASE)


@dataclass(frozen=True)
class AutomodConfig:
    enabled: bool = True
    words_enabled: bool = True
    spam_enabled: bool = True
    mentions_enabled: bool = True
    invites_enabled: bool = True
    raid_enabled: bool = True
    blocked_words: tuple[str, ...] = ()
    max_mentions: int = 10
    spam_threshold: int = 6
    spam_window_seconds: int = 2
    strike_threshold: int = 5
    strike_window_days: int = 7
    mute_role_id: Optional[int] = DEFAULT_MUTE_ROLE_ID
    invite_whitelist: tuple[str, ...] = ()
    exempt_channel_ids: tuple[int, ...] = ()
    exempt_role_ids: tuple[int, ...] = ()
    log_channel_id: Optional[int] = None
    raid_threshold: int = 8
    raid_window_seconds: int = 60
    raid_account_age_days: int = 7
    reminder_hours: int = 24
    audit_excluded_category_ids: tuple[int, ...] = ()

    @classmethod
    def default(cls) -> "AutomodConfig":
        return cls()

    @classmethod
    def from_row(cls, row: Optional[Mapping[str, Any]]) -> "AutomodConfig":
        """Ligne ``automod_config`` (Record ou dict) → config ; ``None`` ou colonne nulle → défaut."""
        if row is None:
            return cls()
        data = dict(row)
        values: dict[str, Any] = {}
        for f in fields(cls):
            value = data.get(f.name)
            if value is None:
                continue
            values[f.name] = tuple(value) if f.name in _TUPLE_FIELDS else value
        return cls(**values)


@dataclass(frozen=True)
class Violation:
    rule: str  # "mot" | "mentions" | "invitation" | "spam"
    detail: str


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    # Retire aussi les caractères de mise en forme (espace de largeur nulle, trait d'union conditionnel…).
    return "".join(
        c for c in decomposed if not unicodedata.combining(c) and unicodedata.category(c) != "Cf"
    ).casefold()


def invite_codes(content: str) -> list[str]:
    return _INVITE_RE.findall(content)


def _blocked_word(cfg: AutomodConfig, content: str) -> Optional[str]:
    text = _normalize(content)
    for word in cfg.blocked_words:
        w = _normalize(word).strip()
        if w and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text):
            return word
    return None


def check_message(cfg: AutomodConfig, content: str, mention_count: int) -> Optional[Violation]:
    """Première infraction trouvée (mots, mentions, invitations), ``None`` sinon."""
    if not cfg.enabled:
        return None
    if cfg.words_enabled:
        word = _blocked_word(cfg, content)
        if word is not None:
            return Violation("mot", f"mot bloqué : {word}")
    if cfg.mentions_enabled and mention_count > cfg.max_mentions:
        return Violation("mentions", f"{mention_count} mentions (maximum {cfg.max_mentions})")
    if cfg.invites_enabled:
        allowed = {c.casefold() for c in cfg.invite_whitelist}
        for code in invite_codes(content):
            if code.casefold() not in allowed:
                return Violation("invitation", f"invitation externe : {code}")
    return None


_ID_MENTION_RE = re.compile(r"<@[!&]?\d+>")
# Pas après « / » : « youtube.com/@chaine » est une adresse. Le point final d'une phrase ne fait pas partie du nom.
_NAME_MENTION_RE = re.compile(r"(?<![\w</])@(?!everyone\b|here\b)\w(?:[\w.-]*\w)?")


def typed_mentions(content: str) -> int:
    """Mentions d'une phrase d'essai tapée sur le site : « <@id> » ou « @Nom », distinctes, hors @everyone."""
    by_id = {m.replace("<@!", "<@") for m in _ID_MENTION_RE.findall(content)}
    return len(by_id) + len({m.casefold() for m in _NAME_MENTION_RE.findall(content)})


class SpamTracker:
    """Vrai quand un membre envoie ``spam_threshold`` messages en ``spam_window_seconds``."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._hits: dict[int, deque[float]] = {}

    def hit(self, user_id: int, cfg: AutomodConfig) -> bool:
        if not (cfg.enabled and cfg.spam_enabled):
            return False
        now = self._clock()
        hits = self._hits.setdefault(user_id, deque())
        hits.append(now)
        while hits and now - hits[0] > cfg.spam_window_seconds:
            hits.popleft()
        return len(hits) >= cfg.spam_threshold


class RaidTracker:
    """Vrai une seule fois par fenêtre quand assez de comptes neufs arrivent."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._joins: deque[float] = deque()
        self._quiet_until = 0.0

    def record(self, account_age_days: float, cfg: AutomodConfig) -> bool:
        if not (cfg.enabled and cfg.raid_enabled) or account_age_days >= cfg.raid_account_age_days:
            return False
        now = self._clock()
        self._joins.append(now)
        while self._joins and now - self._joins[0] > cfg.raid_window_seconds:
            self._joins.popleft()
        if len(self._joins) >= cfg.raid_threshold and now >= self._quiet_until:
            self._quiet_until = now + cfg.raid_window_seconds
            return True
        return False
