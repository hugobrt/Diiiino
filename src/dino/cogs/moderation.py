from __future__ import annotations

from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.bot import DinoBot, Interaction, guild_context, text_channel
from dino.core.errors import UserError
from dino.core.permissions import ensure_can_moderate
from dino.core.text import truncate
from dino.services import audit, moderation

Reason = app_commands.Range[str, 1, 400]
NO_REASON = "Aucune raison"


def _lockable(interaction: discord.Interaction) -> discord.TextChannel | discord.VoiceChannel:
    channel = interaction.channel
    if not isinstance(channel, discord.TextChannel | discord.VoiceChannel):
        raise UserError("Cette commande s'utilise dans un salon, pas dans un fil.")
    return channel


class Moderation(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot

    # Discord ne connaît de permissions que pour le groupe entier : chaque sous-commande
    # vérifie donc elle-même la sienne, côté bot.
    mod = app_commands.Group(
        name="mod",
        description="Commandes de modération",
        default_permissions=discord.Permissions(moderate_members=True),
    )

    async def _audit(self, member: discord.Member, action: str, detail: str) -> None:
        await audit.record(self.bot.db, member.guild.id, member.id, action, detail)

    @mod.command(description="Expulser un membre.")
    @app_commands.checks.has_permissions(kick_members=True)
    @app_commands.checks.bot_has_permissions(kick_members=True)
    async def kick(
        self, interaction: Interaction, member: discord.Member, reason: Reason = NO_REASON
    ) -> None:
        _, actor = guild_context(interaction)
        ensure_can_moderate(actor, member)
        await interaction.response.defer(ephemeral=True)
        await member.kick(reason=f"{actor} : {reason}")
        await self._audit(actor, "mod.kick", f"{member.id} : {reason}")
        await interaction.followup.send(f"👢 {member.mention} expulsé. Raison : {reason}", ephemeral=True)

    @mod.command(description="Bannir un membre.")
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    async def ban(self, interaction: Interaction, member: discord.Member, reason: Reason = NO_REASON) -> None:
        _, actor = guild_context(interaction)
        ensure_can_moderate(actor, member)
        await interaction.response.defer(ephemeral=True)
        await member.ban(reason=f"{actor} : {reason}")
        await self._audit(actor, "mod.ban", f"{member.id} : {reason}")
        await interaction.followup.send(f"🔨 {member.mention} banni. Raison : {reason}", ephemeral=True)

    @mod.command(description="Mettre en isolement.")
    @app_commands.describe(minutes="Durée en minutes (28 jours maximum)")
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.bot_has_permissions(moderate_members=True)
    async def mute(
        self,
        interaction: Interaction,
        member: discord.Member,
        minutes: app_commands.Range[int, 1, 40320],
        reason: Reason = NO_REASON,
    ) -> None:
        _, actor = guild_context(interaction)
        ensure_can_moderate(actor, member)
        await interaction.response.defer(ephemeral=True)
        await member.timeout(timedelta(minutes=minutes), reason=f"{actor} : {reason}")
        await self._audit(actor, "mod.mute", f"{member.id} {minutes} min : {reason}")
        await interaction.followup.send(
            f"🔇 {member.mention} mute {minutes} min. Raison : {reason}", ephemeral=True
        )

    @mod.command(description="Supprimer des messages.")
    @app_commands.describe(amount="Nombre de messages (100 maximum)")
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.checks.bot_has_permissions(manage_messages=True, read_message_history=True)
    async def clear(self, interaction: Interaction, amount: app_commands.Range[int, 1, 100]) -> None:
        _, actor = guild_context(interaction)
        channel = text_channel(interaction)
        await interaction.response.defer(ephemeral=True)
        deleted = await channel.purge(limit=amount)
        await self._audit(actor, "mod.clear", f"salon {channel.id} : {len(deleted)}")
        await interaction.followup.send(f"🧹 {len(deleted)} messages supprimés.", ephemeral=True)

    @mod.command(description="Avertir un membre.")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def warn(self, interaction: Interaction, member: discord.Member, reason: Reason) -> None:
        guild, actor = guild_context(interaction)
        ensure_can_moderate(actor, member)
        await interaction.response.defer(ephemeral=True)
        total = await moderation.add_warning(self.bot.db, guild.id, member.id, actor.id, reason)
        await self._audit(actor, "mod.warn", f"{member.id} : {reason}")
        await interaction.followup.send(f"⚠️ {member.mention} averti. Total : {total}.", ephemeral=True)

    @mod.command(name="warnings", description="Voir les avertissements.")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def show_warnings(self, interaction: Interaction, member: discord.Member) -> None:
        guild, _ = guild_context(interaction)
        await interaction.response.defer(ephemeral=True)
        warnings = await moderation.list_warnings(self.bot.db, guild.id, member.id)
        if not warnings:
            await interaction.followup.send(f"✅ {member.name} est clean.", ephemeral=True)
            return
        embed = discord.Embed(
            title=truncate(f"Avertissements de {member.name}", 256), color=discord.Color.orange()
        )
        # Dix au plus : au-delà, l'embed dépasserait la taille autorisée par Discord.
        for warning in warnings[:10]:
            embed.add_field(
                name=f"N° {warning.id}",
                value=f"{warning.reason}\n<@{warning.moderator_id}>, "
                f"{discord.utils.format_dt(warning.created_at, 'd')}",
                inline=False,
            )
        embed.set_footer(text=f"{len(warnings)} au total. Retirer : /mod unwarn")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @mod.command(description="Retirer un avertissement.")
    @app_commands.describe(numero="Numéro affiché par /mod warnings")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def unwarn(self, interaction: Interaction, numero: app_commands.Range[int, 1]) -> None:
        guild, actor = guild_context(interaction)
        user_id = await moderation.remove_warning(self.bot.db, guild.id, numero)
        if user_id is None:
            raise UserError("Avertissement introuvable sur ce serveur.")
        await self._audit(actor, "mod.unwarn", f"n° {numero}, membre {user_id}")
        await interaction.response.send_message(f"✅ Avertissement n° {numero} retiré.", ephemeral=True)

    @mod.command(description="Verrouiller le salon.")
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_roles=True)
    async def lock(self, interaction: Interaction) -> None:
        guild, actor = guild_context(interaction)
        channel = _lockable(interaction)
        await interaction.response.defer(ephemeral=True)
        overwrite = channel.overwrites_for(guild.default_role)
        await moderation.save_lock(self.bot.db, channel.id, overwrite.send_messages)
        overwrite.update(send_messages=False)
        await channel.set_permissions(guild.default_role, overwrite=overwrite, reason=f"Verrouillé : {actor}")
        await self._audit(actor, "mod.lock", str(channel.id))
        await interaction.followup.send("🔒 Salon verrouillé.", ephemeral=True)

    @mod.command(description="Déverrouiller le salon.")
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_roles=True)
    async def unlock(self, interaction: Interaction) -> None:
        guild, actor = guild_context(interaction)
        channel = _lockable(interaction)
        await interaction.response.defer(ephemeral=True)
        lock = await moderation.get_lock(self.bot.db, channel.id)
        overwrite = channel.overwrites_for(guild.default_role)
        # État d'origine, ou neutre s'il est inconnu : jamais d'autorisation forcée.
        overwrite.update(send_messages=lock.previous_send if lock else None)
        await channel.set_permissions(
            guild.default_role,
            overwrite=None if overwrite.is_empty() else overwrite,
            reason=f"Déverrouillé : {actor}",
        )
        await moderation.clear_lock(self.bot.db, channel.id)
        await self._audit(actor, "mod.unlock", str(channel.id))
        await interaction.followup.send("🔓 Salon déverrouillé.", ephemeral=True)

    @mod.command(description="Régler le slowmode du salon.")
    @app_commands.describe(seconds="Nombre de secondes (0 pour désactiver, 21600 maximum)")
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    async def slowmode(self, interaction: Interaction, seconds: app_commands.Range[int, 0, 21600]) -> None:
        _, actor = guild_context(interaction)
        channel = _lockable(interaction)
        await interaction.response.defer(ephemeral=True)
        await channel.edit(slowmode_delay=seconds)
        await self._audit(actor, "mod.slowmode", f"{channel.id} : {seconds} s")
        await interaction.followup.send(f"⏱️ Slowmode réglé sur **{seconds} secondes**.", ephemeral=True)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Moderation(bot))
