from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from dino.database.engine import Database
from dino.database.models import Ticket

# Réservation sans salon plus vieille que ce délai : création interrompue par un arrêt.
RESERVATION_TIMEOUT = timedelta(minutes=2)


async def reserve(db: Database, guild_id: int, user_id: int) -> int | None:
    """Réserve l'unique ticket ouvert du membre ; None s'il en existe déjà un."""
    async with db.session() as session:
        await session.execute(
            delete(Ticket).where(
                Ticket.guild_id == guild_id,
                Ticket.user_id == user_id,
                Ticket.channel_id.is_(None),
                Ticket.created_at < func.now() - RESERVATION_TIMEOUT,
            )
        )
        return await session.scalar(
            insert(Ticket)
            .values(guild_id=guild_id, user_id=user_id)
            .on_conflict_do_nothing()
            .returning(Ticket.id)
        )


async def attach_channel(db: Database, ticket_id: int, channel_id: int) -> None:
    async with db.session() as session:
        await session.execute(update(Ticket).where(Ticket.id == ticket_id).values(channel_id=channel_id))


async def cancel(db: Database, ticket_id: int) -> None:
    async with db.session() as session:
        await session.execute(delete(Ticket).where(Ticket.id == ticket_id))


async def find_open(db: Database, guild_id: int, user_id: int) -> Ticket | None:
    async with db.session() as session:
        return await session.scalar(
            select(Ticket).where(
                Ticket.guild_id == guild_id, Ticket.user_id == user_id, Ticket.closed_at.is_(None)
            )
        )


async def by_channel(db: Database, channel_id: int) -> Ticket | None:
    async with db.session() as session:
        return await session.scalar(select(Ticket).where(Ticket.channel_id == channel_id))


async def close_channel(db: Database, channel_id: int) -> None:
    async with db.session() as session:
        await session.execute(
            update(Ticket)
            .where(Ticket.channel_id == channel_id, Ticket.closed_at.is_(None))
            .values(closed_at=func.now())
        )
