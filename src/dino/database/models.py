"""Schéma de la base. Toute modification passe par une migration Alembic."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {int: BigInteger, datetime: DateTime(timezone=True), str: Text}  # noqa: RUF012


class ActivityKind(StrEnum):
    GIVEAWAY = "giveaway"
    POLL = "poll"
    REMINDER = "reminder"
    EVENT = "event"


class ActivityStatus(StrEnum):
    OPEN = "open"
    PROCESSING = "processing"
    CLOSED = "closed"
    FAILED = "failed"


class GuildSettings(Base):
    __tablename__ = "guild_settings"

    guild_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    welcome_channel_id: Mapped[int | None]
    welcome_message: Mapped[str | None]
    welcome_image: Mapped[str | None]


class Warning_(Base):
    __tablename__ = "warnings"
    __table_args__ = (Index("ix_warnings_guild_user", "guild_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    guild_id: Mapped[int]
    user_id: Mapped[int]
    moderator_id: Mapped[int]
    reason: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ChannelLock(Base):
    """Permission d'écriture de @everyone avant verrouillage, pour la restaurer."""

    __tablename__ = "channel_locks"

    channel_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    previous_send: Mapped[bool | None]


class AfkStatus(Base):
    __tablename__ = "afk_statuses"

    guild_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    user_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    reason: Mapped[str]
    previous_nick: Mapped[str | None]


class CustomCommand(Base):
    __tablename__ = "custom_commands"

    guild_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str]
    description: Mapped[str]
    color: Mapped[int]


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        # Un seul ticket ouvert par membre : garanti par la base, même en double clic.
        Index(
            "uq_tickets_open_per_user",
            "guild_id",
            "user_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    guild_id: Mapped[int]
    user_id: Mapped[int]
    channel_id: Mapped[int | None] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    closed_at: Mapped[datetime | None]


class PanelRole(Base):
    """Rôles qu'un administrateur a explicitement rendus auto-attribuables."""

    __tablename__ = "panel_roles"

    guild_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    role_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    created_by: Mapped[int]


class TempVoiceChannel(Base):
    __tablename__ = "temp_voice_channels"

    channel_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    guild_id: Mapped[int]
    owner_id: Mapped[int]


class Activity(Base):
    """Giveaway, sondage, rappel ou événement : tout ce qui survit à un redémarrage."""

    __tablename__ = "activities"
    __table_args__ = (
        CheckConstraint("kind IN ('giveaway','poll','reminder','event')", name="ck_activities_kind"),
        CheckConstraint("status IN ('open','processing','closed','failed')", name="ck_activities_status"),
        Index("ix_activities_due", "due_at", postgresql_where=text("status IN ('open','processing')")),
        Index("ix_activities_guild", "guild_id", "kind", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default="open")
    guild_id: Mapped[int]
    channel_id: Mapped[int]
    message_id: Mapped[int | None] = mapped_column(unique=True)
    creator_id: Mapped[int]
    title: Mapped[str]
    due_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(server_default="0")
    # Gagnant tiré : enregistré avant l'annonce pour qu'une reprise ne retire pas au sort.
    winner_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Participant(Base):
    __tablename__ = "participants"

    activity_id: Mapped[int] = mapped_column(
        ForeignKey("activities.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    user_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)


class WebSession(Base):
    __tablename__ = "web_sessions"

    # Seule l'empreinte du jeton est stockée : une fuite de la base ne donne pas de session.
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int]
    username: Mapped[str]
    csrf_token: Mapped[str]
    flash: Mapped[str | None]
    expires_at: Mapped[datetime]


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_guild_date", "guild_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    guild_id: Mapped[int]
    actor_id: Mapped[int]
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
