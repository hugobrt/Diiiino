from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from dino.database.engine import Database
from dino.database.models import AfkStatus


async def load_all(db: Database) -> Sequence[AfkStatus]:
    async with db.session() as session:
        return (await session.scalars(select(AfkStatus))).all()


async def save(db: Database, guild_id: int, user_id: int, reason: str, previous_nick: str | None) -> None:
    """Un second /afk change la raison mais garde le pseudo d'origine."""
    async with db.session() as session:
        await session.execute(
            insert(AfkStatus)
            .values(guild_id=guild_id, user_id=user_id, reason=reason, previous_nick=previous_nick)
            .on_conflict_do_update(
                index_elements=[AfkStatus.guild_id, AfkStatus.user_id], set_={"reason": reason}
            )
        )


async def remove(db: Database, guild_id: int, user_id: int) -> AfkStatus | None:
    async with db.session() as session:
        status: AfkStatus | None = await session.scalar(
            delete(AfkStatus)
            .where(AfkStatus.guild_id == guild_id, AfkStatus.user_id == user_id)
            .returning(AfkStatus)
        )
        return status
