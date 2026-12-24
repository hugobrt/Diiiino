from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import func, select, update

from dino.core.errors import UserError
from dino.database.engine import Database
from dino.database.models import Activity, ActivityKind, ActivityStatus, Ticket, WebSession
from dino.services import activities, afk, guilds, moderation, tickets, web_sessions
from dino.tools.import_json import import_directory
from tests.conftest import alembic_config


async def make_activity(db: Database, kind: ActivityKind, *, message_id: int = 1, due: bool = False) -> int:
    activity = await activities.create(
        db,
        kind=kind,
        guild_id=1,
        channel_id=2,
        creator_id=3,
        title="t",
        message_id=message_id,
        duration=None if kind is ActivityKind.EVENT else timedelta(hours=1),
    )
    if due:
        await expire(db, activity.id)
    return activity.id


async def expire(db: Database, activity_id: int) -> None:
    async with db.session() as session:
        await session.execute(
            update(Activity)
            .where(Activity.id == activity_id)
            .values(due_at=func.now() - timedelta(seconds=1))
        )


async def reload(db: Database, activity_id: int) -> Activity:
    async with db.session() as session:
        return await session.get_one(Activity, activity_id)


def test_models_match_migrations(migrated_url: str) -> None:
    command.check(alembic_config())  # lève une erreur si une migration manque


async def test_warnings_are_isolated_between_guilds(db: Database) -> None:
    assert await moderation.add_warning(db, 1, 10, 99, "a") == 1
    assert await moderation.add_warning(db, 1, 10, 99, "b") == 2
    assert await moderation.add_warning(db, 2, 10, 99, "c") == 1
    first = (await moderation.list_warnings(db, 1, 10))[0]
    assert await moderation.remove_warning(db, 2, first.id) is None
    assert await moderation.remove_warning(db, 1, first.id) == 10
    assert len(await moderation.list_warnings(db, 1, 10)) == 1


async def test_second_lock_keeps_original_state(db: Database) -> None:
    await moderation.save_lock(db, 5, True)
    await moderation.save_lock(db, 5, False)
    lock = await moderation.get_lock(db, 5)
    assert lock is not None and lock.previous_send is True


async def test_concurrent_ticket_requests_create_one(db: Database) -> None:
    results = await asyncio.gather(*(tickets.reserve(db, 1, 10) for _ in range(10)))
    assert sum(result is not None for result in results) == 1
    ticket_id = next(result for result in results if result is not None)
    await tickets.attach_channel(db, ticket_id, 777)
    await tickets.close_channel(db, 777)
    assert await tickets.reserve(db, 1, 10) is not None


async def test_interrupted_ticket_creation_does_not_block_forever(db: Database) -> None:
    await tickets.reserve(db, 1, 10)
    async with db.session() as session:
        await session.execute(update(Ticket).values(created_at=func.now() - timedelta(minutes=5)))
    assert await tickets.reserve(db, 1, 10) is not None


async def test_concurrent_joins_count_once(db: Database) -> None:
    activity_id = await make_activity(db, ActivityKind.GIVEAWAY)
    added = await asyncio.gather(
        *(activities.join(db, 1, user, ActivityKind.GIVEAWAY) for user in [7] * 5 + [8])
    )
    assert sum(added) == 2
    assert list(await activities.participants(db, activity_id)) == [7, 8]


async def test_closed_or_wrong_activity_rejects_joins(db: Database) -> None:
    activity_id = await make_activity(db, ActivityKind.GIVEAWAY)
    with pytest.raises(UserError):
        await activities.toggle(db, 1, 7, ActivityKind.EVENT)
    await expire(db, activity_id)
    with pytest.raises(UserError):
        await activities.join(db, 1, 7, ActivityKind.GIVEAWAY)


async def test_event_toggle_and_single_close(db: Database) -> None:
    event_id = await make_activity(db, ActivityKind.EVENT)
    assert await activities.toggle(db, 1, 7, ActivityKind.EVENT) == (True, 1)
    assert await activities.toggle(db, 1, 7, ActivityKind.EVENT) == (False, 0)
    assert [(a.id, n) for a, n in await activities.open_events(db, 1)] == [(event_id, 0)]
    with pytest.raises(UserError):
        await activities.close_event(db, 2, event_id)  # autre serveur
    results = await asyncio.gather(
        *(activities.close_event(db, 1, event_id) for _ in range(4)), return_exceptions=True
    )
    assert sum(isinstance(result, Activity) for result in results) == 1


async def test_due_activity_claimed_once_then_recovered(db: Database) -> None:
    activity_id = await make_activity(db, ActivityKind.POLL, due=True)
    await make_activity(db, ActivityKind.POLL, message_id=2)  # pas encore échue
    batches = await asyncio.gather(*(activities.claim_due(db) for _ in range(4)))
    assert [a.id for batch in batches for a in batch] == [activity_id]
    assert not await activities.claim_due(db)
    await expire(db, activity_id)  # délai de reprise écoulé après un arrêt brutal
    claimed = await activities.claim_due(db)
    assert [(a.id, a.attempts) for a in claimed] == [(activity_id, 2)]


async def test_retries_are_bounded(db: Database) -> None:
    activity_id = await make_activity(db, ActivityKind.REMINDER, due=True)
    for attempt in range(1, activities.MAX_ATTEMPTS + 1):
        (activity,) = await activities.claim_due(db)
        retried = await activities.retry_or_fail(db, activity, permanent=False)
        assert retried is (attempt < activities.MAX_ATTEMPTS)
        await expire(db, activity_id)
    assert not await activities.claim_due(db)
    assert (await reload(db, activity_id)).status == ActivityStatus.FAILED


async def test_quota(db: Database) -> None:
    for n in range(activities.MAX_POLLS_PER_USER):
        await activities.ensure_quota(db, ActivityKind.POLL, 3)
        await make_activity(db, ActivityKind.POLL, message_id=n + 1)
    with pytest.raises(UserError):
        await activities.ensure_quota(db, ActivityKind.POLL, 3)
    await activities.ensure_quota(db, ActivityKind.POLL, 4)


async def test_afk_keeps_first_nickname(db: Database) -> None:
    await afk.save(db, 1, 10, "a", "Pseudo")
    await afk.save(db, 1, 10, "b", "[AFK] Pseudo")
    status = await afk.remove(db, 1, 10)
    assert status is not None and (status.reason, status.previous_nick) == ("b", "Pseudo")
    assert await afk.remove(db, 1, 10) is None


async def test_custom_commands_resist_injection_and_limits(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    evil = "'); DROP TABLE custom_commands; --"
    await guilds.save_command(db, 1, "a", evil, "d", "#ffffff")
    stored = await guilds.get_command(db, 1, "a")
    assert stored is not None and stored.title == evil
    assert await guilds.get_command(db, 2, "a") is None
    monkeypatch.setattr(guilds, "MAX_CUSTOM_COMMANDS", 3)
    results = await asyncio.gather(
        *(guilds.save_command(db, 1, f"c{n}", "t", "d", "#ffffff") for n in range(6)),
        return_exceptions=True,
    )
    assert sum(isinstance(result, UserError) for result in results) == 4
    await guilds.save_command(db, 1, "a", "modifié", "d", "#ffffff")  # modifier reste possible


async def test_web_session_hashed_and_expiring(db: Database) -> None:
    token = await web_sessions.create(db, 5, "u")
    assert await web_sessions.get(db, token) is not None
    assert await web_sessions.get(db, "autre") is None
    async with db.session() as session:
        assert await session.scalar(select(WebSession.token_hash)) != token
        await session.execute(update(WebSession).values(expires_at=func.now()))
    assert await web_sessions.get(db, token) is None


async def test_second_instance_waits_for_first(db: Database) -> None:
    order: list[str] = []
    entered = asyncio.Event()

    async def second() -> None:
        await entered.wait()
        async with db.single_instance(poll_seconds=0.01):
            order.append("seconde")

    task = asyncio.create_task(second())
    async with db.single_instance():
        entered.set()
        await asyncio.sleep(0.1)
        order.append("première terminée")
    await asyncio.wait_for(task, 5)
    assert order == ["première terminée", "seconde"]


async def test_json_import(db: Database, tmp_path: Path) -> None:
    config = {"1": {"welcome_channel": "42", "welcome_message": "Salut {user}", "welcome_image": ""}}
    commands = {
        "1": {
            "stream": {"title": "T", "description": "D", "color": "#00FF00"},
            "vide": {"title": "", "description": "D", "color": "#00FF00"},
        }
    }
    (tmp_path / "config.json").write_text(json.dumps(config))
    (tmp_path / "commands.json").write_text(json.dumps(commands))
    await import_directory(db, tmp_path, dry_run=True)
    assert await guilds.get_settings(db, 1) is None
    report = await import_directory(db, tmp_path, dry_run=False)
    assert report.imported == 2 and len(report.skipped) == 1
    settings = await guilds.get_settings(db, 1)
    assert settings is not None and settings.welcome_channel_id == 42
    assert (await import_directory(db, tmp_path, dry_run=False)).imported == 0  # réexécutable
