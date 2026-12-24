"""Connexion à PostgreSQL et verrou d'instance unique."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

log = logging.getLogger(__name__)

_INSTANCE_LOCK_KEY = 0x64696E6F  # « dino »


class Database:
    def __init__(self, url: str) -> None:
        self.engine = create_async_engine(
            url,
            pool_size=5,
            max_overflow=5,
            pool_timeout=10,
            pool_pre_ping=True,
            connect_args={"timeout": 10, "command_timeout": 15},
        )
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Une transaction : validée à la sortie, annulée en cas d'exception."""
        async with self._sessions.begin() as session:
            yield session

    async def ping(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    @asynccontextmanager
    async def single_instance(self, poll_seconds: float = 2.0) -> AsyncIterator[None]:
        """Attend d'être la seule instance active.

        Pendant un déploiement Render, l'ancienne et la nouvelle instance cohabitent :
        sans ce verrou, chaque message et chaque commande seraient traités deux fois.
        """
        async with self.engine.connect() as raw:
            connection = await raw.execution_options(isolation_level="AUTOCOMMIT")
            query = text("SELECT pg_try_advisory_lock(:key)")
            waiting = False
            while not await connection.scalar(query, {"key": _INSTANCE_LOCK_KEY}):
                if not waiting:
                    log.info("Une autre instance est active, attente de son arrêt")
                    waiting = True
                await asyncio.sleep(poll_seconds)
            try:
                yield
            finally:
                await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _INSTANCE_LOCK_KEY})

    async def close(self) -> None:
        await self.engine.dispose()
