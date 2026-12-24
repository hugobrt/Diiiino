from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from dino.database.engine import Database
from dino.database.models import ChannelLock, Warning_


async def add_warning(db: Database, guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
    """Enregistre l'avertissement et renvoie le total du membre sur ce serveur."""
    async with db.session() as session:
        session.add(Warning_(guild_id=guild_id, user_id=user_id, moderator_id=moderator_id, reason=reason))
        await session.flush()
        total = await session.scalar(
            select(func.count())
            .select_from(Warning_)
            .where(Warning_.guild_id == guild_id, Warning_.user_id == user_id)
        )
        return total or 0


async def list_warnings(db: Database, guild_id: int, user_id: int) -> Sequence[Warning_]:
    async with db.session() as session:
        rows = await session.scalars(
            select(Warning_)
            .where(Warning_.guild_id == guild_id, Warning_.user_id == user_id)
            .order_by(Warning_.id.desc())
        )
        return rows.all()


async def remove_warning(db: Database, guild_id: int, warning_id: int) -> int | None:
    """Supprime un avertissement de ce serveur ; renvoie le membre concerné."""
    async with db.session() as session:
        return await session.scalar(
            delete(Warning_)
            .where(Warning_.id == warning_id, Warning_.guild_id == guild_id)
            .returning(Warning_.user_id)
        )


async def save_lock(db: Database, channel_id: int, previous_send: bool | None) -> None:
    """Mémorise l'état d'origine ; un second verrouillage ne l'écrase pas."""
    async with db.session() as session:
        await session.execute(
            insert(ChannelLock)
            .values(channel_id=channel_id, previous_send=previous_send)
            .on_conflict_do_nothing()
        )


async def get_lock(db: Database, channel_id: int) -> ChannelLock | None:
    async with db.session() as session:
        return await session.get(ChannelLock, channel_id)


async def clear_lock(db: Database, channel_id: int) -> None:
    async with db.session() as session:
        await session.execute(delete(ChannelLock).where(ChannelLock.channel_id == channel_id))
