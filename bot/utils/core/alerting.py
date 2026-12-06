"""Logique d'alerte de santé (module pur, sans E/S ni horloge).

Copié à l'identique dans ``web-api/alerting.py`` : un test du bot vérifie que les deux fichiers sont
identiques. Toute modification se fait des deux côtés.
"""
from collections import deque
from enum import Enum


class Transition(Enum):
    NONE = "none"
    DOWN = "down"              # la panne vient d'être constatée : alerter
    STILL_DOWN = "still_down"  # toujours en panne, rappel espacé : alerter
    RECOVERED = "recovered"    # retour à la normale : le dire une fois


class DownTracker:
    """Suit des vérifications successives et ne signale que les changements d'état.

    ``threshold`` échecs consécutifs déclarent la panne ; ensuite un rappel au plus toutes les
    ``renotify_s`` secondes ; le premier succès après une panne renvoie ``RECOVERED``.
    """

    def __init__(self, threshold: int = 3, renotify_s: float = 1800):
        self.threshold = threshold
        self.renotify_s = renotify_s
        self._fails = 0
        self._down = False
        self._last_alert = 0.0

    def record(self, ok: bool, now: float) -> Transition:
        if ok:
            was_down = self._down
            self._fails = 0
            self._down = False
            return Transition.RECOVERED if was_down else Transition.NONE
        self._fails += 1
        if not self._down:
            if self._fails >= self.threshold:
                self._down = True
                self._last_alert = now
                return Transition.DOWN
            return Transition.NONE
        if now - self._last_alert >= self.renotify_s:
            self._last_alert = now
            return Transition.STILL_DOWN
        return Transition.NONE


class RateWindow:
    """Compte des événements sur une fenêtre glissante ; ``hit`` renvoie vrai quand il faut alerter.

    Alerte quand ``limit`` événements tombent dans ``window_s`` secondes, puis au plus une fois
    toutes les ``renotify_s`` secondes tant que cela dure.
    """

    def __init__(self, limit: int, window_s: float = 300, renotify_s: float = 1800):
        self.limit = limit
        self.window_s = window_s
        self.renotify_s = renotify_s
        self._events: deque[float] = deque()
        self._last_alert: float | None = None

    def hit(self, now: float) -> bool:
        self._events.append(now)
        while self._events and now - self._events[0] > self.window_s:
            self._events.popleft()
        if len(self._events) < self.limit:
            return False
        if self._last_alert is not None and now - self._last_alert < self.renotify_s:
            return False
        self._last_alert = now
        return True
