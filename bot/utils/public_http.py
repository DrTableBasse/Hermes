"""Adresse saisie sur le site : répond-elle une image ? Seules les adresses publiques sont contactées.

Le filtre est posé dans le résolveur de noms (l'adresse vérifiée est celle qui est contactée) et sur les adresses
écrites en chiffres, que le résolveur ne voit pas. Chaque redirection repasse par les mêmes contrôles ; le corps
n'est jamais lu.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket

import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver
from yarl import URL

logger = logging.getLogger(__name__)

MAX_REDIRECTS = 3
# Pour toute la chaîne, redirections comprises : web-api abandonne à 20 s.
TIMEOUT = 8


class Unreachable(Exception):
    """Le serveur visé n'a pas répondu."""


class Refused(Exception):
    """Adresse interne : jamais contactée."""


def is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return (mapped or ip).is_global and not (mapped or ip).is_multicast


class PublicResolver(AbstractResolver):
    def __init__(self, resolver: AbstractResolver | None = None):
        self._resolver = resolver or DefaultResolver()
        self.refused = False

    async def resolve(self, host, port=0, family=socket.AF_INET):
        found = await self._resolver.resolve(host, port, family)
        public = [entry for entry in found if is_public(entry["host"])]
        if not public:
            self.refused = True
            raise OSError(f"{host} : adresse interne")
        return public

    async def close(self):
        await self._resolver.close()


def _check_literal(url: URL) -> None:
    """Contrôle l'hôte tel qu'aiohttp le contactera : yarl ramène « １２７.0.0.1 » à « 127.0.0.1 »."""
    host = url.raw_host
    if url.scheme not in ("http", "https") or not host:
        raise Refused
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return  # un nom : le résolveur filtrera
    if not is_public(host):
        raise Refused


async def content_type(url: str) -> tuple[int, str]:
    """``(statut, type de contenu)`` de l'adresse, redirections suivies ; ``Refused`` ou ``Unreachable``."""
    resolver = PublicResolver()
    connector = aiohttp.TCPConnector(resolver=resolver, use_dns_cache=False)
    try:
        async with asyncio.timeout(TIMEOUT), aiohttp.ClientSession(connector=connector) as session:
            target = URL(url)
            for _ in range(MAX_REDIRECTS + 1):
                _check_literal(target)
                async with session.get(target, allow_redirects=False) as response:
                    location = response.headers.get("Location")
                    if response.status in (301, 302, 303, 307, 308) and location:
                        target = target.join(URL(location))
                        continue
                    return response.status, response.headers.get("Content-Type", "")
            raise Unreachable
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as e:
        if resolver.refused:
            raise Refused from e
        logger.warning("Vérification d'une adresse : pas de réponse (%s)", type(e).__name__)
        raise Unreachable from e
