import asyncpg
import os
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

_pool: Optional[asyncpg.Pool] = None

# Budget de temps : une base saturée doit faire échouer vite (le site affiche alors ses
# sections dégradées) plutôt que suspendre chaque requête. Connexion et attente d'une
# connexion libre : 5 s ; requête : 10 s.
POOL_TIMEOUT_S = 5
COMMAND_TIMEOUT_S = 10


async def init_pool():
    global _pool
    _pool = await asyncpg.create_pool(
        host=os.getenv('PG_HOST', 'localhost'),
        port=int(os.getenv('PG_PORT', '5432')),
        database=os.getenv('PG_DB'),
        user=os.getenv('PG_USER'),
        password=os.getenv('PG_PASSWORD'),
        # Par worker : PG_POOL_MAX × WEB_CONCURRENCY doit tenir dans max_connections de PostgreSQL
        # (voir compose.yml), avec le bot, le site, la sauvegarde et une marge pour psql.
        min_size=2,
        max_size=int(os.getenv('PG_POOL_MAX', '10')),
        timeout=POOL_TIMEOUT_S,
        command_timeout=COMMAND_TIMEOUT_S,
    )


async def close_pool():
    if _pool:
        await _pool.close()


@asynccontextmanager
async def get_conn():
    conn = await _pool.acquire(timeout=POOL_TIMEOUT_S)
    try:
        yield conn
    finally:
        await _pool.release(conn)


async def fetch(q: str, *args) -> List[Dict[str, Any]]:
    async with get_conn() as conn:
        rows = await conn.fetch(q, *args)
        return [dict(r) for r in rows]


async def fetchrow(q: str, *args) -> Optional[Dict[str, Any]]:
    async with get_conn() as conn:
        row = await conn.fetchrow(q, *args)
        return dict(row) if row else None


async def fetchval(q: str, *args):
    async with get_conn() as conn:
        return await conn.fetchval(q, *args)


async def execute(q: str, *args):
    async with get_conn() as conn:
        return await conn.execute(q, *args)


async def executemany(q: str, params: list):
    async with get_conn() as conn:
        await conn.executemany(q, params)
