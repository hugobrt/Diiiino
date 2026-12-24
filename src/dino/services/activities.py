"""Giveaways, sondages, rappels et événements persistants."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dino.core.errors import UserError
from dino.database.engine import Database
from dino.database.models import Activity, ActivityKind, ActivityStatus, Participant

MAX_ATTEMPTS = 5
MAX_REMINDERS_PER_USER = 25
MAX_POLLS_PER_USER = 5
# Une activité prise en charge puis abandonnée (arrêt brutal) est reprise après ce délai.
CLAIM_TIMEOUT = timedelta(minutes=5)

_LIMITS = {ActivityKind.REMINDER: MAX_REMINDERS_PER_USER, ActivityKind.POLL: MAX_POLLS_PER_USER}


async def ensure_quota(db: Database, kind: ActivityKind, user_id: int) -> None:
    limit = _LIMITS[kind]
    async with db.session() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(Activity)
            .where(
                Activity.kind == kind,
                Activity.creator_id == user_id,
                Activity.status.in_((ActivityStatus.OPEN, ActivityStatus.PROCESSING)),
            )
        )
    if (count or 0) >= limit:
        raise UserError(f"Tu en as déjà {limit} en cours : attends qu'il s'en termine un.")


async def create(
    db: Database,
    *,
    kind: ActivityKind,
    guild_id: int,
    channel_id: int,
    creator_id: int,
    title: str,
    message_id: int | None = None,
    duration: timedelta | None = None,
) -> Activity:
    activity = Activity(
        kind=kind,
        status=ActivityStatus.OPEN,
        guild_id=guild_id,
        channel_id=channel_id,
        message_id=message_id,
        creator_id=creator_id,
        title=title,
        due_at=now() + duration if duration else None,
        attempts=0,
    )
    async with db.session() as session:
        session.add(activity)
    return activity


def now() -> datetime:
    return datetime.now(UTC)


async def _lock_open(session: AsyncSession, message_id: int, kind: ActivityKind) -> int:
    activity_id = await session.scalar(
        select(Activity.id)
        .where(
            Activity.message_id == message_id,
            Activity.kind == kind,
            Activity.status == ActivityStatus.OPEN,
            or_(Activity.due_at.is_(None), Activity.due_at > func.now()),
        )
        .with_for_update(read=True)
    )
    if activity_id is None:
        raise UserError("C'est terminé ou introuvable.")
    return activity_id


async def join(db: Database, message_id: int, user_id: int, kind: ActivityKind) -> bool:
    """Inscrit un membre ; False s'il l'était déjà."""
    async with db.session() as session:
        activity_id = await _lock_open(session, message_id, kind)
        added = await session.scalar(
            insert(Participant)
            .values(activity_id=activity_id, user_id=user_id)
            .on_conflict_do_nothing()
            .returning(Participant.user_id)
        )
        return added is not None


async def toggle(db: Database, message_id: int, user_id: int, kind: ActivityKind) -> tuple[bool, int]:
    """Inscrit ou désinscrit ; renvoie (inscrit, nombre de participants)."""
    async with db.session() as session:
        activity_id = await _lock_open(session, message_id, kind)
        removed = await session.scalar(
            delete(Participant)
            .where(Participant.activity_id == activity_id, Participant.user_id == user_id)
            .returning(Participant.user_id)
        )
        if removed is None:
            await session.execute(
                insert(Participant).values(activity_id=activity_id, user_id=user_id).on_conflict_do_nothing()
            )
        count = await session.scalar(
            select(func.count()).select_from(Participant).where(Participant.activity_id == activity_id)
        )
        return removed is None, count or 0


async def participants(db: Database, activity_id: int) -> Sequence[int]:
    async with db.session() as session:
        rows = await session.scalars(
            select(Participant.user_id)
            .where(Participant.activity_id == activity_id)
            .order_by(Participant.user_id)
        )
        return rows.all()


async def open_events(db: Database, guild_id: int) -> Sequence[tuple[Activity, int]]:
    count = (
        select(func.count())
        .select_from(Participant)
        .where(Participant.activity_id == Activity.id)
        .correlate(Activity)
        .scalar_subquery()
    )
    async with db.session() as session:
        rows = await session.execute(
            select(Activity, count)
            .where(
                Activity.guild_id == guild_id,
                Activity.kind == ActivityKind.EVENT,
                Activity.status == ActivityStatus.OPEN,
            )
            .order_by(Activity.id)
        )
        return [(row[0], row[1]) for row in rows]


async def close_event(db: Database, guild_id: int, activity_id: int) -> Activity:
    """Clôture atomique : un double envoi du formulaire n'annonce qu'une fois."""
    async with db.session() as session:
        activity: Activity | None = await session.scalar(
            update(Activity)
            .where(
                Activity.id == activity_id,
                Activity.guild_id == guild_id,
                Activity.kind == ActivityKind.EVENT,
                Activity.status == ActivityStatus.OPEN,
            )
            .values(status=ActivityStatus.CLOSED)
            .returning(Activity)
        )
    if activity is None:
        raise UserError("Événement introuvable ou déjà clôturé.")
    return activity


async def claim_due(db: Database, limit: int = 20) -> Sequence[Activity]:
    """Réserve les activités échues. `due_at` sert aussi de délai de reprise."""
    due = (
        select(Activity.id)
        .where(
            Activity.status.in_((ActivityStatus.OPEN, ActivityStatus.PROCESSING)),
            Activity.due_at <= func.now(),
        )
        .order_by(Activity.due_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    async with db.session() as session:
        rows = await session.scalars(
            update(Activity)
            .where(Activity.id.in_(due))
            .values(
                status=ActivityStatus.PROCESSING,
                attempts=Activity.attempts + 1,
                due_at=func.now() + CLAIM_TIMEOUT,
            )
            .returning(Activity)
        )
        return rows.all()


async def finish(db: Database, activity_id: int) -> None:
    async with db.session() as session:
        await session.execute(
            update(Activity).where(Activity.id == activity_id).values(status=ActivityStatus.CLOSED)
        )


async def retry_or_fail(db: Database, activity: Activity, *, permanent: bool) -> bool:
    """Replanifie avec un délai croissant ; renvoie False en cas d'abandon."""
    failed = permanent or activity.attempts >= MAX_ATTEMPTS
    values: dict[str, object] = {"status": ActivityStatus.FAILED}
    if not failed:
        values = {"due_at": now() + timedelta(seconds=30 * 2**activity.attempts)}
    async with db.session() as session:
        await session.execute(update(Activity).where(Activity.id == activity.id).values(**values))
    return not failed


async def set_winner(db: Database, activity_id: int, winner_id: int) -> None:
    async with db.session() as session:
        await session.execute(update(Activity).where(Activity.id == activity_id).values(winner_id=winner_id))
