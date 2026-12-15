"""État partagé entre les processus de web-api (plusieurs workers uvicorn), dans Redis.

Sans ``REDIS_URL`` (tests, pile e2e), tout se replie sur le processus seul : chaque fonction se comporte
comme si ce processus était le seul. Une panne de Redis ne bloque jamais une requête : on retombe sur le
comportement d'un processus seul (au pire, une alerte en double, jamais une alerte perdue).
"""
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

PREFIX = "hermes:web-api:"
_client = None  # redis.asyncio.Redis, créé au premier usage


def url() -> str:
    return os.getenv("REDIS_URL", "").strip()


def client():
    """Client Redis asynchrone, ou ``None`` sans ``REDIS_URL``."""
    global _client
    if not url():
        return None
    if _client is None:
        import redis.asyncio as redis_async
        # Délais courts : Redis est sur le réseau Docker ; s'il ne répond pas, on se passe de lui.
        _client = redis_async.from_url(url(), socket_timeout=0.5, socket_connect_timeout=0.5,
                                       decode_responses=True)
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        try:
            await _client.aclose()
        except Exception:
            pass
        _client = None


async def claim(key: str, ttl_s: int) -> bool:
    """Vrai si ce processus prend ``key`` pour ``ttl_s`` secondes (personne ne l'avait).

    Sans Redis, ou Redis en panne : vrai (le processus décide seul, comme avant).
    """
    redis = client()
    if redis is None:
        return True
    try:
        return bool(await redis.set(PREFIX + key, "1", nx=True, ex=ttl_s))
    except Exception as e:
        logger.warning("Redis injoignable (claim) : %s", type(e).__name__)
        return True


async def release(key: str) -> None:
    redis = client()
    if redis is None:
        return
    try:
        await redis.delete(PREFIX + key)
    except Exception as e:
        logger.warning("Redis injoignable (release) : %s", type(e).__name__)


async def count_in_window(key: str, window_s: int) -> int:
    """Incrémente un compteur qui expire après ``window_s`` ; renvoie sa valeur (0 sans Redis)."""
    redis = client()
    if redis is None:
        return 0
    try:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(PREFIX + key)
            pipe.expire(PREFIX + key, window_s, nx=True)
            value, _ = await pipe.execute()
        return int(value)
    except Exception as e:
        logger.warning("Redis injoignable (compteur) : %s", type(e).__name__)
        return 0


async def window_count(key: str, window_s: int, now: float) -> int:
    """Nombre d'événements notés par ``window_add`` dans les ``window_s`` dernières secondes.

    Lève si Redis est absent ou en panne : l'appelant décide (pour un quota, refuser vaut mieux que l'oublier).
    """
    redis = client()
    async with redis.pipeline(transaction=True) as pipe:
        pipe.zremrangebyscore(PREFIX + key, "-inf", now - window_s)
        pipe.zcard(PREFIX + key)
        _, count = await pipe.execute()
    return int(count)


async def window_add(key: str, window_s: int, now: float) -> None:
    redis = client()
    async with redis.pipeline(transaction=True) as pipe:
        pipe.zadd(PREFIX + key, {f"{now:.6f}": now})
        pipe.expire(PREFIX + key, window_s)
        await pipe.execute()


async def claim_strict(key: str, ttl_s: int) -> bool:
    """Comme ``claim``, mais lève si Redis est en panne (un verrou de quota ne s'accorde pas à l'aveugle)."""
    return bool(await client().set(PREFIX + key, "1", nx=True, ex=ttl_s))


FLAG_TTL_S = 2 * 3600  # toute clé a une échéance (Redis en volatile-lru) ; le chef la repose à chaque rappel


async def set_flag(key: str, value: bool) -> None:
    redis = client()
    if redis is None:
        return
    try:
        if value:
            await redis.set(PREFIX + key, "1", ex=FLAG_TTL_S)
        else:
            await redis.delete(PREFIX + key)
    except Exception as e:
        logger.warning("Redis injoignable (set_flag) : %s", type(e).__name__)


async def get_flag(key: str) -> Optional[bool]:
    """Valeur partagée, ou ``None`` si elle est inconnue (sans Redis, ou Redis en panne)."""
    redis = client()
    if redis is None:
        return None
    try:
        return bool(await redis.exists(PREFIX + key))
    except Exception as e:
        logger.warning("Redis injoignable (get_flag) : %s", type(e).__name__)
        return None
