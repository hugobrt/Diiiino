"""Vrais objets discord.py construits hors ligne : la logique de permissions est donc réelle."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord

OWNER, BOT, ADMIN, MODERATOR, MEMBER, OTHER = 1, 2, 3, 4, 5, 6
GUILD = 100
ROLE_PLAIN, ROLE_MOD, ROLE_BOT, ROLE_ADMIN, ROLE_SENSITIVE, ROLE_HIGH = 201, 202, 203, 204, 205, 206
CHANNEL, STAFF_CHANNEL, CATEGORY, VOICE = 301, 302, 303, 304

P = discord.Permissions
BASE = P(view_channel=True, send_messages=True, read_message_history=True, connect=True)
_ROLES = [
    (GUILD, "@everyone", 0, BASE),
    (ROLE_PLAIN, "Joueur", 1, P.none()),
    (ROLE_SENSITIVE, "Sensible", 2, P(ban_members=True)),
    (ROLE_MOD, "Modo", 3, P(moderate_members=True)),
    (ROLE_ADMIN, "Admin", 4, P(administrator=True)),
    (ROLE_BOT, "Bot", 5, P(administrator=True)),
    (ROLE_HIGH, "Haut", 6, P.none()),
]
_MEMBERS = {
    OWNER: [],
    BOT: [ROLE_BOT],
    ADMIN: [ROLE_ADMIN],
    MODERATOR: [ROLE_MOD],
    MEMBER: [],
    OTHER: [],
}


def _hidden(target: int) -> list[dict[str, Any]]:
    return [{"id": str(target), "type": 0, "allow": "0", "deny": str(P(view_channel=True).value)}]


def make_guild(name: str = "Dinocore") -> discord.Guild:
    state = MagicMock()
    state.self_id = BOT
    state.user.id = BOT
    state.shard_count = None
    state.http = AsyncMock()
    state.member_cache_flags = discord.MemberCacheFlags.all()
    state.store_user = lambda data, **_: discord.User(state=state, data=data)
    state.allowed_mentions = None

    def channel(id_: int, type_: int, label: str, **extra: Any) -> dict[str, Any]:
        base = {"id": str(id_), "type": type_, "name": label, "position": 0, "permission_overwrites": []}
        return base | extra

    data: dict[str, Any] = {
        "id": str(GUILD),
        "name": name,
        "owner_id": str(OWNER),
        "member_count": 6,
        "roles": [
            {
                "id": str(id_),
                "name": label,
                "position": position,
                "permissions": str(permissions.value),
                "color": 0,
                "colors": {"primary_color": 0, "secondary_color": None, "tertiary_color": None},
                "hoist": False,
                "managed": False,
                "mentionable": False,
            }
            for id_, label, position, permissions in _ROLES
        ],
        "members": [
            {
                "user": {"id": str(id_), "username": f"user{id_}", "discriminator": "0", "avatar": None},
                "roles": [str(role) for role in roles],
                "joined_at": "2024-01-01T00:00:00+00:00",
                "flags": 0,
            }
            for id_, roles in _MEMBERS.items()
        ],
        "channels": [
            channel(CHANNEL, 0, "general"),
            channel(STAFF_CHANNEL, 0, "staff", permission_overwrites=_hidden(GUILD)),
            channel(CATEGORY, 4, "prive", permission_overwrites=_hidden(GUILD)),
            channel(VOICE, 2, "vocal", parent_id=str(CATEGORY), bitrate=64000, user_limit=0),
        ],
    }
    guild = discord.Guild(data=data, state=state)  # type: ignore[arg-type]
    state._get_guild = lambda _id: guild
    return guild


def member(guild: discord.Guild, id_: int) -> discord.Member:
    found = guild.get_member(id_)
    assert found is not None
    return found


def role(guild: discord.Guild, id_: int) -> discord.Role:
    found = guild.get_role(id_)
    assert found is not None
    return found


def make_interaction(bot: Any, guild: discord.Guild, user_id: int, channel: Any = None) -> MagicMock:
    interaction = MagicMock(spec=discord.Interaction)
    interaction.client = bot
    interaction.guild = guild
    interaction.guild_id = guild.id
    interaction.user = member(guild, user_id)
    interaction.channel = channel or guild.get_channel(CHANNEL)
    interaction.permissions = interaction.channel.permissions_for(interaction.user)
    interaction.app_permissions = interaction.channel.permissions_for(guild.me)
    interaction.created_at = discord.utils.utcnow()
    interaction.message = None
    interaction.response = MagicMock()
    for name in ("send_message", "defer", "edit_message", "send_modal"):
        setattr(interaction.response, name, AsyncMock())
    interaction.response.is_done.return_value = False
    interaction.followup = MagicMock(send=AsyncMock())
    interaction.original_response = AsyncMock()
    return interaction


def said(interaction: MagicMock) -> str:
    """Tout le texte renvoyé à l'utilisateur."""
    calls = interaction.response.send_message.call_args_list + interaction.followup.send.call_args_list
    return "\n".join(str(call.args[0] if call.args else call.kwargs.get("content", "")) for call in calls)


def http_error(cls: type[discord.HTTPException], status: int) -> discord.HTTPException:
    return cls(MagicMock(status=status, reason="test"), "test")
