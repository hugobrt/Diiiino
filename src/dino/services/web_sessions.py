from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import delete, func, select, update

from dino.database.engine import Database
from dino.database.models import WebSession

LIFETIME = timedelta(hours=12)


def _hash(token: str) -> str:
    # Le jeton porte 256 bits d'aléa : une empreinte simple suffit, sans sel.
    return hashlib.sha256(token.encode()).hexdigest()


async def create(db: Database, user_id: int, username: str) -> str:
    token = secrets.token_urlsafe(32)
    async with db.session() as session:
        await session.execute(delete(WebSession).where(WebSession.expires_at < func.now()))
        session.add(
            WebSession(
                token_hash=_hash(token),
                user_id=user_id,
                username=username,
                csrf_token=secrets.token_urlsafe(32),
                expires_at=func.now() + LIFETIME,
            )
        )
    return token


async def get(db: Database, token: str) -> WebSession | None:
    async with db.session() as session:
        return await session.scalar(
            select(WebSession).where(
                WebSession.token_hash == _hash(token), WebSession.expires_at > func.now()
            )
        )


async def set_flash(db: Database, row: WebSession, message: str | None) -> None:
    async with db.session() as session:
        await session.execute(
            update(WebSession).where(WebSession.token_hash == row.token_hash).values(flash=message)
        )


async def revoke(db: Database, row: WebSession) -> None:
    async with db.session() as session:
        await session.execute(delete(WebSession).where(WebSession.token_hash == row.token_hash))
