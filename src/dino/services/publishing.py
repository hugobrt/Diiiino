"""Publication de panneaux, partagée par les commandes slash et le dashboard."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import discord

from dino.core.bot import DinoBot
from dino.core.errors import UserError
from dino.core.permissions import ensure_can_offer_role
from dino.core.text import truncate
from dino.database.models import ActivityKind
from dino.services import activities, guilds
from dino.views.activities import EventView
from dino.views.roles import AcceptRulesButton, RoleButton

log = logging.getLogger(__name__)

RULES_FOOTER = "Clique sur le bouton pour accepter et prouver que tu n'es pas un robot."
DEFAULT_RULES = (
    "Voici les règles à respecter !\n\n"
    "**1. Respect**\nAucune insulte n'est tolérée.\n\n"
    "**2. Pas de spam**\nLe spam est interdit.\n\n"
    "**3. Publicité**\nLa pub pour d'autres serveurs est interdite."
)

type Sendable = discord.TextChannel | discord.VoiceChannel | discord.StageChannel | discord.Thread


async def publish_role_panel(
    bot: DinoBot, actor: discord.Member, channel: Sendable, roles: Sequence[discord.Role]
) -> None:
    unique = list(dict.fromkeys(roles))
    if not unique:
        raise UserError("Choisis au moins un rôle.")
    if len(unique) > 25:
        raise UserError("Maximum 25 rôles.")
    for role in unique:
        ensure_can_offer_role(actor, role)
    view = discord.ui.View(timeout=None)
    for role in unique:
        view.add_item(RoleButton(role.id, truncate(role.name, 80)))
    await guilds.allow_roles(bot.db, actor.guild.id, [role.id for role in unique], actor.id)
    embed = discord.Embed(
        title="🎨 Rôles auto-attribuables",
        description="Choisis tes rôles en cliquant sur les boutons ci-dessous !",
        color=discord.Color.purple(),
    )
    await channel.send(embed=embed, view=view)


async def publish_rules(
    bot: DinoBot,
    actor: discord.Member,
    channel: Sendable,
    role: discord.Role,
    text: str = DEFAULT_RULES,
    message_id: int | None = None,
) -> None:
    ensure_can_offer_role(actor, role)
    await guilds.allow_roles(bot.db, actor.guild.id, [role.id], actor.id)
    embed = discord.Embed(title="📜 Règlement", description=text, color=discord.Color.dark_blue())
    embed.set_footer(text=RULES_FOOTER)
    view = discord.ui.View(timeout=None)
    view.add_item(AcceptRulesButton(role.id))
    if message_id is None:
        await channel.send(embed=embed, view=view)
        return
    try:
        await channel.get_partial_message(message_id).edit(embed=embed, view=view)
    except discord.HTTPException as error:
        raise UserError("Message introuvable dans ce salon, ou il n'est pas de moi.") from error


def event_embed(title: str, description: str, date: str, count: int) -> discord.Embed:
    embed = discord.Embed(
        title=truncate(f"📅 {title}", 256), description=description, color=discord.Color.green()
    )
    embed.add_field(name="🗓️ Date / Heure", value=date, inline=False)
    embed.add_field(name="👥 Participants", value=str(count), inline=False)
    return embed


async def publish_event(
    bot: DinoBot, actor: discord.Member, channel: Sendable, title: str, description: str, date: str
) -> None:
    message = await channel.send(embed=event_embed(title, description, date, 0), view=EventView())
    try:
        await activities.create(
            bot.db,
            kind=ActivityKind.EVENT,
            guild_id=actor.guild.id,
            channel_id=channel.id,
            creator_id=actor.id,
            title=title,
            message_id=message.id,
        )
    except Exception:
        await message.delete()
        raise


def mention_chunks(user_ids: Sequence[int], size: int = 80) -> list[str]:
    """Découpe pour respecter 2000 caractères et 100 mentions par message."""
    return [
        ", ".join(f"<@{user_id}>" for user_id in user_ids[start : start + size])
        for start in range(0, len(user_ids), size)
    ]


async def close_event(bot: DinoBot, guild: discord.Guild, activity_id: int) -> None:
    activity = await activities.close_event(bot.db, guild.id, activity_id)
    people = await activities.participants(bot.db, activity.id)
    channel = guild.get_channel_or_thread(activity.channel_id)
    if not isinstance(
        channel, discord.TextChannel | discord.VoiceChannel | discord.StageChannel | discord.Thread
    ):
        log.info("Événement %s clôturé sans annonce : salon supprimé", activity.id)
        return
    header = f"🎉 L'événement **{activity.title}** est clôturé !"
    if not people:
        await channel.send(f"{header} Aucun participant.")
    else:
        await channel.send(f"{header} Participants :")
        for chunk in mention_chunks(people):
            await channel.send(chunk)
    if activity.message_id is None:
        return
    try:
        message = await channel.fetch_message(activity.message_id)
        if message.embeds:
            embed = message.embeds[0]
            embed.color = discord.Color.red()
            embed.set_field_at(1, name="👥 Participants (Clôturé)", value=str(len(people)), inline=False)
            await message.edit(embed=embed, view=None)
    except discord.NotFound:
        log.info("Message de l'événement %s supprimé", activity.id)
