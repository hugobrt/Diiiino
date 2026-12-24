from __future__ import annotations

import asyncio
import logging
from typing import Self

import discord

from dino.core.bot import DinoBot, guild_context
from dino.core.errors import UserError
from dino.services import audit, tickets
from dino.views.base import SafeView

log = logging.getLogger(__name__)

STAFF_CHANNEL_ACCESS = discord.PermissionOverwrite(
    view_channel=True, send_messages=True, read_message_history=True
)


async def ensure_can_close(interaction: discord.Interaction[DinoBot]) -> discord.TextChannel:
    """Auteur du ticket ou staff. Les salons d'avant la refonte sont réservés au staff."""
    _, member = guild_context(interaction)
    channel = interaction.channel
    if not isinstance(channel, discord.TextChannel):
        raise UserError("Ce salon n'est pas un ticket.")
    ticket = await tickets.by_channel(interaction.client.db, channel.id)
    if ticket is None and not channel.name.startswith("ticket-"):
        raise UserError("Ce salon n'est pas un ticket.")
    is_author = ticket is not None and ticket.user_id == member.id
    if not (is_author or member.guild_permissions.manage_guild):
        raise UserError("Seuls l'auteur du ticket et le staff peuvent le fermer.")
    return channel


class TicketView(SafeView):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Ouvrir un Ticket", style=discord.ButtonStyle.primary, emoji="🎫", custom_id="open_ticket"
    )
    async def open_ticket(
        self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]
    ) -> None:
        guild, member = guild_context(interaction)
        db = interaction.client.db
        await interaction.response.defer(ephemeral=True, thinking=True)

        ticket_id = await tickets.reserve(db, guild.id, member.id)
        if ticket_id is None:
            existing = await tickets.find_open(db, guild.id, member.id)
            if existing is None or existing.channel_id is None:
                raise UserError("Ton ticket est déjà en cours de création.")
            if guild.get_channel(existing.channel_id) is not None:
                raise UserError(f"Tu as déjà un ticket : <#{existing.channel_id}>")
            # Salon supprimé pendant que le bot était hors ligne.
            await tickets.close_channel(db, existing.channel_id)
            ticket_id = await tickets.reserve(db, guild.id, member.id)
            if ticket_id is None:
                raise UserError("Ton ticket est déjà en cours de création.")

        channel: discord.TextChannel | None = None
        try:
            overwrites: dict[discord.Role | discord.Member | discord.Object, discord.PermissionOverwrite] = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                member: STAFF_CHANNEL_ACCESS,
                guild.me: STAFF_CHANNEL_ACCESS,
            }
            for role in guild.roles:
                if role.permissions.manage_guild and not role.is_default():
                    overwrites[role] = STAFF_CHANNEL_ACCESS
            channel = await guild.create_text_channel(
                f"ticket-{member.name}", overwrites=overwrites, reason=f"Ticket de {member}"
            )
            await tickets.attach_channel(db, ticket_id, channel.id)
        except Exception:
            await tickets.cancel(db, ticket_id)
            if channel is not None:
                await channel.delete(reason="Création du ticket interrompue")
            raise

        embed = discord.Embed(
            title="🎫 Ticket Ouvert",
            description=f"Bienvenue {member.mention} ! Un membre du staff arrive vite.",
            color=discord.Color.blue(),
        )
        await channel.send(embed=embed, view=CloseTicketView())
        await interaction.followup.send(f"✅ Ton ticket a été créé : {channel.mention}", ephemeral=True)


class CloseTicketView(SafeView):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Fermer le Ticket", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="close_ticket"
    )
    async def close_ticket(
        self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]
    ) -> None:
        await ensure_can_close(interaction)
        await interaction.response.send_message(
            "Fermer ce ticket ? Le salon et ses messages seront supprimés définitivement.",
            view=ConfirmCloseView(),
            ephemeral=True,
        )


class ConfirmCloseView(SafeView):
    def __init__(self) -> None:
        super().__init__(timeout=60)

    @discord.ui.button(label="Oui, fermer", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        channel = await ensure_can_close(interaction)
        self.stop()
        await interaction.response.edit_message(content="🗑️ Fermeture du ticket dans 5 secondes...", view=None)
        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"Ticket fermé par {interaction.user}")
        except discord.NotFound:
            log.info("Ticket %s déjà supprimé", channel.id)
        await tickets.close_channel(interaction.client.db, channel.id)
        await audit.record(
            interaction.client.db, channel.guild.id, interaction.user.id, "ticket.close", channel.name
        )
