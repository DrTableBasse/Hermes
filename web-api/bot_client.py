"""Client HTTP minimal vers l'API interne du bot.

Toute erreur (réseau, délai, statut >= 400, corps non JSON) renvoie ``None`` :
l'appelant décide quoi faire quand le bot est injoignable. Un silence (délai, connexion) est en plus
journalisé en ``ERROR`` : il part au salon d'alertes.
"""
import asyncio
import functools
import logging
import os
import re
import time
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Optional

import httpx

logger = logging.getLogger(__name__)

# Sans ``verify=``, chaque ``AsyncClient()`` relit tout le magasin de certificats, de façon synchrone (la boucle
# est bloquée). Construit une fois ici, pour les appels au bot.
SSL_CONTEXT = httpx.create_ssl_context()

bot_is_down = False  # tenu par health_watch : la panne est déjà annoncée, inutile d'ajouter les appels


def report_silence(method: str, path: str, exc: Exception) -> None:
    """Le bot n'a pas répondu (délai, connexion). Un refus ou un 5xx du bot n'est pas un silence."""
    path = path.split("?")[0]
    if bot_is_down or path == "/health":
        return
    template = re.sub(r"\d+", ":id", path)
    call = f"{method.upper()} {template}"
    # Une seule signature pour tout le bot : un redémarrage ne doit pas faire une alerte par adresse.
    message = f"Le bot n'a pas répondu : {call} ({type(exc).__name__})"
    logger.error(message, exc_info=exc, extra={"signature": "bot sans réponse", "summary": message})


def report_rejection(method: str, path: str, response: httpx.Response) -> None:
    """Jeton refusé (401) ou champ attendu par le bot et non envoyé (422 ``missing``) : un défaut d'Hermes. Les autres
    422 (refus voulus, valeur saisie par un membre hors limites) ne sont pas signalés."""
    try:
        invalid = response.status_code == 422 and any(
            error["type"] == "missing" for error in response.json()["detail"])
    except Exception:  # ``detail`` en texte : un refus voulu du bot
        invalid = False
    if response.status_code != 401 and not invalid:
        return
    template = re.sub(r"\d+", ":id", path.split("?")[0])
    message = f"Le bot rejette l'appel : {method.upper()} {template} -> {response.status_code}"
    signature = "bot rejette le jeton" if response.status_code == 401 else f"bot rejette {template}"
    logger.error(message, extra={"signature": signature, "summary": message})


def _url(path: str) -> str:
    return f"{os.getenv('BOT_API_URL', 'http://bot:8001')}{path}"


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.getenv('BOT_API_TOKEN', '')}"}


async def _request(method: str, path: str, timeout: float, **kwargs) -> Optional[dict]:
    try:
        async with httpx.AsyncClient(timeout=timeout, verify=SSL_CONTEXT) as client:
            r = await client.request(method, _url(path), headers=_headers(), **kwargs)
        if r.status_code >= 400:
            logger.warning("bot %s %s -> %s", method, path, r.status_code)
            report_rejection(method, path, r)
            return None
        return r.json()
    except httpx.TransportError as e:
        report_silence(method, path, e)
        return None
    except Exception as e:  # JSON invalide
        logger.warning("bot %s %s injoignable : %s", method, path, e)
        return None


async def bot_get(path: str, timeout: float = 1.5) -> Optional[dict]:
    return await _request("GET", path, timeout)


async def bot_post(path: str, json: Optional[dict] = None, timeout: float = 1.5) -> Optional[dict]:
    return await _request("POST", path, timeout, json=json)


# ── Cache TTL minimal ─────────────────────────────────────────────────────────

CACHE_MAX = 5000  # entrées ; certaines clés dépendent du visiteur (lfg:games:{viewer}), la taille doit être bornée

_cache: "OrderedDict[str, tuple]" = OrderedDict()  # clé -> (échéance monotonic, valeur), du plus ancien au plus récent
_inflight: dict = {}  # clé -> Future du calcul en cours


def clear_cache() -> None:
    _cache.clear()


async def cached(key: str, ttl: float, coro_factory: Callable[[], Awaitable[Any]]) -> Any:
    """Valeur en cache pour ``key`` pendant ``ttl`` secondes, sinon ``await coro_factory()``.

    Un résultat ``None`` n'est pas mémorisé (pas de relevé, bot muet : on réessaie). Des appels simultanés sur
    une même clé expirée attendent un seul calcul : sans cela, 1 000 visiteurs à l'expiration font 1 000
    appels au bot ou à la base.
    """
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        _cache.move_to_end(key)
        return hit[1]
    task = _inflight.get(key)
    if task is None:
        async def compute():
            try:
                value = await coro_factory()
                if value is not None:
                    _cache[key] = (time.monotonic() + ttl, value)
                    _cache.move_to_end(key)
                    while len(_cache) > CACHE_MAX:
                        _cache.popitem(last=False)
                return value
            finally:
                _inflight.pop(key, None)

        # Tâche à part : un visiteur qui s'en va (requête annulée) n'annule pas le calcul des autres.
        task = asyncio.ensure_future(compute())
        task.add_done_callback(lambda t: t.cancelled() or t.exception())  # erreur lue même sans attente
        _inflight[key] = task
    return await asyncio.shield(task)


def cached_route(ttl: float, exclude: tuple = ("request",)):
    """Décorateur de route publique : réponse en cache ``ttl`` secondes par jeu de paramètres.

    À poser **sous** ``@limiter.limit`` (le débit reste compté à chaque appel). Jamais sur une route dont la
    réponse dépend du visiteur : la clé n'est faite que des paramètres de la route, hors ``exclude``.
    """
    def decorate(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            params = sorted((k, repr(v)) for k, v in kwargs.items() if k not in exclude)
            key = f"route:{fn.__module__}.{fn.__qualname__}:{params}"

            async def load():
                return {"value": await fn(*args, **kwargs)}  # enveloppé : une réponse vide se garde aussi
            return (await cached(key, ttl, load))["value"]
        return wrapper
    return decorate
