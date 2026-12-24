from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from dino.config import normalize_database_url
from dino.core.bot import DinoBot
from dino.database.engine import Database
from dino.database.models import Base
from dino.tasks.scheduler import Scheduler


def alembic_config() -> Config:
    return Config(str(Path(__file__).parent.parent / "alembic.ini"))


@pytest.fixture(scope="session")
def database_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """PostgreSQL embarqué, ou TEST_DATABASE_URL (base jetable : elle est vidée)."""
    external = os.environ.get("TEST_DATABASE_URL")
    if external:
        yield external
        return
    os.environ["LC_ALL"] = "C.UTF-8"
    from pixeltable_pgserver import get_server  # type: ignore[attr-defined]

    server = get_server(tmp_path_factory.mktemp("pg"))
    try:
        yield server.get_uri()
    finally:
        server.cleanup()


@pytest.fixture(scope="session")
def migrated_url(database_url: str) -> str:
    """Le schéma des tests vient des vraies migrations, pas de create_all."""
    os.environ["DATABASE_URL"] = database_url
    command.upgrade(alembic_config(), "head")
    return database_url


@pytest.fixture
async def db(migrated_url: str) -> AsyncIterator[Database]:
    database = Database(normalize_database_url(migrated_url))
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with database.session() as session:
        await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield database
    await database.close()


@pytest.fixture
async def bot(db: Database) -> AsyncIterator[DinoBot]:
    """Bot réel, modules chargés, jamais connecté à Discord."""
    instance = DinoBot(db)
    # Les tests appellent run_once() eux-mêmes.
    with patch.object(Scheduler, "start"), patch.object(instance.tree, "sync", AsyncMock(return_value=[])):
        await instance.setup_hook()
    yield instance
    await instance.close()
