from __future__ import annotations

import logging

from dino.core.text import truncate
from dino.database.engine import Database
from dino.database.models import AuditLog

log = logging.getLogger(__name__)


async def record(db: Database, guild_id: int, actor_id: int, action: str, detail: str = "") -> None:
    log.info("Audit serveur=%s acteur=%s action=%s", guild_id, actor_id, action)
    async with db.session() as session:
        session.add(
            AuditLog(guild_id=guild_id, actor_id=actor_id, action=action, detail=truncate(detail, 1000))
        )
