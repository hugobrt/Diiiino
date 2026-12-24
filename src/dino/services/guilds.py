"""Réglages par serveur : accueil, rôles auto-attribuables, commandes personnalisées."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from dino.core.errors import UserError
from dino.core.text import parse_color, parse_image_url, require_text
from dino.database.engine import Database
from dino.database.models import CustomCommand, GuildSettings, PanelRole

DEFAULT_WELCOME = "Bienvenue {user} !"
MAX_CUSTOM_COMMANDS = 100
COMMAND_NAME = re.compile(r"[\w-]{1,32}")


def render_welcome(template: str, *, user: str, server: str, count: int) -> str:
    """Remplacement en une passe : un nom de serveur contenant « {user} » reste inerte."""
    values = {"user": user, "server": server, "count": str(count)}
    return re.sub(r"\{(user|server|count)\}", lambda match: values[match[1]], template)[:4096]


async def get_settings(db: Database, guild_id: int) -> GuildSettings | None:
    async with db.session() as session:
        return await session.get(GuildSettings, guild_id)


async def save_welcome(
    db: Database, guild_id: int, channel_id: int | None, message: str, image: str | None
) -> None:
    values = {
        "welcome_channel_id": channel_id,
        "welcome_message": require_text(message or DEFAULT_WELCOME, 2000, "Message"),
        "welcome_image": parse_image_url(image),
    }
    async with db.session() as session:
        await session.execute(
            insert(GuildSettings)
            .values(guild_id=guild_id, **values)
            .on_conflict_do_update(index_elements=[GuildSettings.guild_id], set_=values)
        )


async def allow_roles(db: Database, guild_id: int, role_ids: Iterable[int], actor_id: int) -> None:
    rows = [{"guild_id": guild_id, "role_id": role_id, "created_by": actor_id} for role_id in role_ids]
    async with db.session() as session:
        await session.execute(insert(PanelRole).values(rows).on_conflict_do_nothing())


async def is_role_allowed(db: Database, guild_id: int, role_id: int) -> bool:
    async with db.session() as session:
        return await session.get(PanelRole, (guild_id, role_id)) is not None


async def forget_role(db: Database, guild_id: int, role_id: int) -> None:
    async with db.session() as session:
        await session.execute(
            delete(PanelRole).where(PanelRole.guild_id == guild_id, PanelRole.role_id == role_id)
        )


def normalize_command_name(raw: str) -> str:
    name = raw.strip().lower().replace(" ", "_").replace("!", "")
    if not COMMAND_NAME.fullmatch(name):
        raise UserError("Nom invalide : 32 caractères maximum, lettres, chiffres, _ et -.")
    return name


async def save_command(
    db: Database, guild_id: int, name: str, title: str, description: str, color: str
) -> str:
    name = normalize_command_name(name)
    values = {
        "title": require_text(title, 256, "Titre"),
        "description": require_text(description, 4000, "Description"),
        "color": parse_color(color),
    }
    async with db.session() as session:
        # Sérialise les écritures du serveur pour que la limite tienne en concurrence.
        await session.execute(select(func.pg_advisory_xact_lock(guild_id)))
        others = await session.scalar(
            select(func.count())
            .select_from(CustomCommand)
            .where(CustomCommand.guild_id == guild_id, CustomCommand.name != name)
        )
        if (others or 0) >= MAX_CUSTOM_COMMANDS:
            raise UserError(f"Limite de {MAX_CUSTOM_COMMANDS} commandes atteinte.")
        await session.execute(
            insert(CustomCommand)
            .values(guild_id=guild_id, name=name, **values)
            .on_conflict_do_update(index_elements=[CustomCommand.guild_id, CustomCommand.name], set_=values)
        )
    return name


async def get_command(db: Database, guild_id: int, name: str) -> CustomCommand | None:
    async with db.session() as session:
        return await session.get(CustomCommand, (guild_id, name))


async def list_commands(db: Database, guild_id: int) -> Sequence[CustomCommand]:
    async with db.session() as session:
        rows = await session.scalars(
            select(CustomCommand).where(CustomCommand.guild_id == guild_id).order_by(CustomCommand.name)
        )
        return rows.all()


async def delete_command(db: Database, guild_id: int, name: str) -> bool:
    async with db.session() as session:
        deleted = await session.scalar(
            delete(CustomCommand)
            .where(CustomCommand.guild_id == guild_id, CustomCommand.name == name)
            .returning(CustomCommand.name)
        )
        return deleted is not None
