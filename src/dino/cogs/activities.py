from __future__ import annotations

from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.bot import DinoBot, Interaction, guild_context, text_channel
from dino.database.models import ActivityKind
from dino.services import activities
from dino.tasks.scheduler import Scheduler
from dino.views.activities import EventView, GiveawayView

Minutes = app_commands.Range[int, 1, 43200]  # 30 jours


class Activities(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot
        self.scheduler = Scheduler(bot)

    async def cog_load(self) -> None:
        self.bot.add_view(GiveawayView())
        self.bot.add_view(EventView())
        self.scheduler.start()

    async def cog_unload(self) -> None:
        self.scheduler.stop()

    async def _register(
        self, interaction: Interaction, kind: ActivityKind, title: str, minutes: int
    ) -> discord.InteractionMessage:
        """Enregistre l'activité portée par la réponse ; retire le message si la base échoue."""
        guild, member = guild_context(interaction)
        message = await interaction.original_response()
        try:
            await activities.create(
                self.bot.db,
                kind=kind,
                guild_id=guild.id,
                channel_id=text_channel(interaction).id,
                creator_id=member.id,
                title=title,
                message_id=message.id,
                duration=timedelta(minutes=minutes),
            )
        except Exception:
            await message.delete()
            raise
        return message

    @app_commands.command(description="Lancer un giveaway !")
    @app_commands.describe(duration_minutes="Durée en minutes", prize="Le lot à gagner")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(view_channel=True, send_messages=True)
    async def giveaway(
        self, interaction: Interaction, duration_minutes: Minutes, prize: app_commands.Range[str, 1, 200]
    ) -> None:
        end = discord.utils.utcnow() + timedelta(minutes=duration_minutes)
        embed = discord.Embed(
            title="🎉 GIVEAWAY !",
            description=f"**Lot :** {prize}\n**Fin :** {discord.utils.format_dt(end, 'R')}",
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(embed=embed, view=GiveawayView())
        await self._register(interaction, ActivityKind.GIVEAWAY, prize, duration_minutes)

    @app_commands.command(description="Créer un sondage automatique.")
    @app_commands.describe(question="Ta question", minutes="Durée en minutes (défaut : 5)")
    @app_commands.checks.cooldown(1, 30, key=lambda i: (i.guild_id, i.user.id))
    @app_commands.checks.bot_has_permissions(
        view_channel=True, send_messages=True, add_reactions=True, read_message_history=True
    )
    async def sondage(
        self, interaction: Interaction, question: app_commands.Range[str, 1, 1000], minutes: Minutes = 5
    ) -> None:
        await activities.ensure_quota(self.bot.db, ActivityKind.POLL, interaction.user.id)
        end = discord.utils.utcnow() + timedelta(minutes=minutes)
        embed = discord.Embed(
            title="📊 Sondage",
            description=f"{question}\n\nFin {discord.utils.format_dt(end, 'R')}. Votez ci-dessous !",
            color=discord.Color.gold(),
        )
        embed.set_author(name=interaction.user.name, icon_url=interaction.user.display_avatar.url)
        await interaction.response.send_message(embed=embed)
        message = await self._register(interaction, ActivityKind.POLL, question, minutes)
        await message.add_reaction("✅")
        await message.add_reaction("❌")

    @app_commands.command(description="Te rappelle de faire quelque chose.")
    @app_commands.describe(minutes="Dans combien de minutes", chose="De quoi te rappeler ?")
    @app_commands.checks.cooldown(3, 60, key=lambda i: i.user.id)
    @app_commands.checks.bot_has_permissions(view_channel=True, send_messages=True)
    async def rappel(
        self,
        interaction: Interaction,
        minutes: app_commands.Range[int, 1, 525600],
        chose: app_commands.Range[str, 1, 500],
    ) -> None:
        guild, member = guild_context(interaction)
        await activities.ensure_quota(self.bot.db, ActivityKind.REMINDER, member.id)
        activity = await activities.create(
            self.bot.db,
            kind=ActivityKind.REMINDER,
            guild_id=guild.id,
            channel_id=text_channel(interaction).id,
            creator_id=member.id,
            title=chose,
            duration=timedelta(minutes=minutes),
        )
        when = discord.utils.format_dt(activity.due_at, "R") if activity.due_at else ""
        await interaction.response.send_message(
            f"⏰ C'est noté {member.mention} ! Rappel {when} : « {chose} ».",
            allowed_mentions=discord.AllowedMentions.none(),
        )


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Activities(bot))
