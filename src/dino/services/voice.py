from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, select

from dino.database.engine import Database
from dino.database.models import TempVoiceChannel


async def register(db: Database, channel_id: int, guild_id: int, owner_id: int) -> None:
    async with db.session() as session:
        session.add(TempVoiceChannel(channel_id=channel_id, guild_id=guild_id, owner_id=owner_id))


async def get(db: Database, channel_id: int) -> TempVoiceChannel | None:
    async with db.session() as session:
        return await session.get(TempVoiceChannel, channel_id)


async def owned_by(db: Database, guild_id: int, owner_id: int) -> Sequence[TempVoiceChannel]:
    async with db.session() as session:
        rows = await session.scalars(
            select(TempVoiceChannel).where(
                TempVoiceChannel.guild_id == guild_id, TempVoiceChannel.owner_id == owner_id
            )
        )
        return rows.all()


async def all_channels(db: Database) -> Sequence[TempVoiceChannel]:
    async with db.session() as session:
        return (await session.scalars(select(TempVoiceChannel))).all()


async def forget(db: Database, channel_id: int) -> None:
    async with db.session() as session:
        await session.execute(delete(TempVoiceChannel).where(TempVoiceChannel.channel_id == channel_id))
