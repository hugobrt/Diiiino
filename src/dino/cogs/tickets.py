from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.bot import DinoBot, Interaction, text_channel
from dino.services import tickets
from dino.views.tickets import CloseTicketView, TicketView


class Tickets(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_view(TicketView())
        self.bot.add_view(CloseTicketView())

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        await tickets.close_channel(self.bot.db, channel.id)

    @app_commands.command(name="ticket-setup", description="Créer le panneau des tickets.")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True, manage_roles=True, send_messages=True)
    async def ticket_setup(self, interaction: Interaction) -> None:
        embed = discord.Embed(
            title="🎫 Support - Tickets",
            description="Besoin d'aide ? Clique sur le bouton ci-dessous pour ouvrir un salon privé "
            "avec le staff.",
            color=discord.Color.blue(),
        )
        await text_channel(interaction).send(embed=embed, view=TicketView())
        await interaction.response.send_message("✅ Panneau créé !", ephemeral=True)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Tickets(bot))
