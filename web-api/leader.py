"""Un seul processus de web-api fait le travail de fond unique (surveillance du bot, cloche, purge RGPD).

Avec plusieurs workers uvicorn, chacun exécute le ``lifespan``. Le « chef » est celui qui tient un verrou
consultatif PostgreSQL de session, sur une connexion à lui (hors du pool) : si son processus meurt, la
connexion se ferme, le verrou tombe, et un autre processus le reprend au plus tard ``RETRY_S`` après.
"""
import asyncio
import logging
import os
from typing import Awaitable, Callable, List

import asyncpg

logger = logging.getLogger(__name__)

LOCK_KEY = 0x48_45_52_4D_45_53  # « HERMES » : clé propre à web-api
RETRY_S = 30
CHECK_S = 30

is_leader = False


async def _connect() -> asyncpg.Connection:
    return await asyncpg.connect(
        host=os.getenv('PG_HOST', 'localhost'),
        port=int(os.getenv('PG_PORT', '5432')),
        database=os.getenv('PG_DB'),
        user=os.getenv('PG_USER'),
        password=os.getenv('PG_PASSWORD'),
        timeout=5,
        command_timeout=10,
    )


async def _stop(tasks: List[asyncio.Task]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def leader_loop(factories: List[Callable[[], Awaitable[None]]]) -> None:
    """Tente sans cesse de devenir chef ; chef, lance ``factories`` et les arrête s'il perd le verrou."""
    global is_leader
    while True:
        conn = None
        tasks: List[asyncio.Task] = []
        try:
            conn = await _connect()
            if await conn.fetchval("SELECT pg_try_advisory_lock($1)", LOCK_KEY):
                is_leader = True
                logger.info("web-api (pid %s) fait le travail de fond", os.getpid())
                tasks = [asyncio.create_task(f()) for f in factories]
                while True:  # la connexion porte le verrou : la vérifier, c'est vérifier le verrou
                    await asyncio.sleep(CHECK_S)
                    await conn.fetchval("SELECT 1")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if is_leader:
                logger.warning("Verrou du travail de fond perdu : %s", type(e).__name__)
            else:
                logger.warning("Verrou du travail de fond inaccessible : %s", type(e).__name__)
        finally:
            is_leader = False
            await _stop(tasks)
            if conn is not None:
                try:
                    await conn.close(timeout=2)
                except Exception:
                    conn.terminate()
        await asyncio.sleep(RETRY_S)
