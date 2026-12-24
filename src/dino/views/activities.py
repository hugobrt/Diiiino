from __future__ import annotations

import logging
from typing import Self

import discord

from dino.core.bot import DinoBot
from dino.core.errors import UserError
from dino.database.models import ActivityKind
from dino.services import activities
from dino.views.base import SafeView

log = logging.getLogger(__name__)


def _message(interaction: discord.Interaction[DinoBot]) -> discord.Message:
    if interaction.message is None:
        raise UserError("Message introuvable.")
    return interaction.message


class GiveawayView(SafeView):
    """Vue unique pour tous les giveaways : le message identifie le bon."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Participer", style=discord.ButtonStyle.primary, emoji="🎉", custom_id="giveaway_join"
    )
    async def join(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        added = await activities.join(
            interaction.client.db, _message(interaction).id, interaction.user.id, ActivityKind.GIVEAWAY
        )
        await interaction.response.send_message(
            "✅ Tu participes ! Bonne chance." if added else "❌ Tu participes déjà !", ephemeral=True
        )


class EventView(SafeView):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Je participe !", style=discord.ButtonStyle.success, emoji="🎟️", custom_id="event_join"
    )
    async def toggle(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        message = _message(interaction)
        joined, count = await activities.toggle(
            interaction.client.db, message.id, interaction.user.id, ActivityKind.EVENT
        )
        await interaction.response.send_message(
            "✅ Ta participation est confirmée !" if joined else "❌ Tu as retiré ta participation.",
            ephemeral=True,
        )
        if message.embeds:
            embed = message.embeds[0]
            embed.set_field_at(1, name="👥 Participants", value=str(count), inline=False)
            try:
                await message.edit(embed=embed)
            except discord.HTTPException as error:
                # Le compteur affiché est secondaire : l'inscription est enregistrée.
                log.warning("Compteur de l'événement %s non mis à jour : %s", message.id, error)
