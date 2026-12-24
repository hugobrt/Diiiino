from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.bot import DinoBot, Interaction, text_channel
from dino.services import voice
from dino.views.voice import VoiceControlView, VoiceView

log = logging.getLogger(__name__)


class TempVoice(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_view(VoiceView())
        self.bot.add_view(VoiceControlView())

    async def _delete_if_empty(self, channel: discord.VoiceChannel) -> None:
        if channel.members or await voice.get(self.bot.db, channel.id) is None:
            return
        try:
            await channel.delete(reason="Salon temporaire vide")
        except discord.NotFound:
            log.info("Salon temporaire %s déjà supprimé", channel.id)
        except discord.HTTPException as error:
            # La ligne est conservée : nouvelle tentative au prochain démarrage.
            log.warning("Salon temporaire %s non supprimé : %s", channel.id, error)
            return
        await voice.forget(self.bot.db, channel.id)

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Rattrape ce qui s'est passé pendant que le bot était hors ligne."""
        for row in await voice.all_channels(self.bot.db):
            guild = self.bot.get_guild(row.guild_id)
            if guild is None or guild.unavailable:
                continue
            channel = guild.get_channel(row.channel_id)
            if isinstance(channel, discord.VoiceChannel):
                await self._delete_if_empty(channel)
            else:
                await voice.forget(self.bot.db, row.channel_id)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        if isinstance(before.channel, discord.VoiceChannel) and before.channel != after.channel:
            await self._delete_if_empty(before.channel)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if isinstance(channel, discord.VoiceChannel):
            await voice.forget(self.bot.db, channel.id)

    @app_commands.command(
        name="voice-setup", description="Créer le panneau pour générer des salons vocaux personnalisés."
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(
        manage_channels=True,
        manage_roles=True,
        move_members=True,
        mute_members=True,
        deafen_members=True,
        send_messages=True,
    )
    async def voice_setup(self, interaction: Interaction) -> None:
        embed = discord.Embed(
            title="🔊 Salons Vocaux Personnalisés",
            description="Clique sur le bouton ci-dessous pour créer ton propre salon vocal !\n\n"
            "Tu pourras le configurer (nom et limite de personnes) et tu en seras le propriétaire. "
            "Il sera supprimé automatiquement quand tout le monde le quittera.",
            color=discord.Color.blurple(),
        )
        await text_channel(interaction).send(embed=embed, view=VoiceView())
        await interaction.response.send_message("✅ Panneau vocal créé !", ephemeral=True)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(TempVoice(bot))
