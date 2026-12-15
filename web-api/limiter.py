import os

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request


def client_ip(request: Request) -> str:
    """IP réelle du visiteur.

    web-api n'est joignable que depuis le réseau Docker interne ; sans ce relais,
    tous les visiteurs partageraient l'IP du conteneur `web` et donc un seul
    compteur. `X-Client-IP` est posé d'autorité dans le conteneur `web` par
    `web/runtime/client-ip.cjs`, avant Next, sur chaque requête entrante (IP de
    la socket, ou en-tête `TRUSTED_IP_HEADER` du proxy de confiance) : la valeur
    envoyée par le navigateur est écrasée, y compris sur le rewrite `/media/*`.
    """
    ip = request.headers.get("x-client-ip", "").strip()
    return ip or get_remote_address(request)


def _storage() -> dict:
    """Compteurs dans Redis quand il y a plusieurs workers : sinon chacun aurait les siens, et un visiteur
    aurait la limite multipliée par leur nombre.

    Exception assumée à « aucune E/S bloquante » : slowapi n'a pas de stockage asynchrone. Redis est sur
    le réseau Docker (moins d'une milliseconde) et le délai est borné à 100 ms ; Redis en panne, les
    compteurs passent en mémoire (``in_memory_fallback``) au lieu de refuser ou de bloquer les requêtes.
    """
    url = os.getenv("REDIS_URL", "").strip()
    if not url:
        return {}
    return {
        "storage_uri": url,
        "storage_options": {"socket_timeout": 0.1, "socket_connect_timeout": 0.1},
        "in_memory_fallback_enabled": True,
        "key_prefix": "hermes:web-api:rl",
    }


# Limite par défaut sur toutes les routes ; les routes sensibles ajoutent la leur.
limiter = Limiter(key_func=client_ip, default_limits=["120/minute"], **_storage())
