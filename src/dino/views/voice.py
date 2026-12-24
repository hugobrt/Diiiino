from __future__ import annotations

import asyncio
from typing import Any, Self

import discord

from dino.core.bot import DinoBot, guild_context
from dino.core.errors import UserError
from dino.services import voice
from dino.views.base import SafeModal, SafeView

type Overwrites = dict[discord.Role | discord.Member | discord.Object, discord.PermissionOverwrite]


async def owned_channel(interaction: discord.Interaction[Any]) -> discord.VoiceChannel:
    """Salon temporaire courant, si l'utilisateur en est bien le propriétaire."""
    channel = interaction.channel
    if not isinstance(channel, discord.VoiceChannel):
        raise UserError("Ce panneau ne fonctionne que dans un salon vocal temporaire.")
    row = await voice.get(interaction.client.db, channel.id)
    if row is None:
        raise UserError("Ce salon n'est plus géré par le bot.")
    if row.owner_id != interaction.user.id:
        raise UserError("Tu n'es pas le propriétaire de ce salon !")
    return channel


def initial_overwrites(
    category: discord.CategoryChannel | None, owner: discord.Member, me: discord.Member
) -> Overwrites:
    """Hérite de la catégorie : un salon créé dans un espace privé le reste."""
    overwrites: Overwrites = dict(category.overwrites) if category else {}
    overwrites[owner] = discord.PermissionOverwrite(
        view_channel=True,
        connect=True,
        manage_channels=True,
        move_members=True,
        mute_members=True,
        deafen_members=True,
    )
    overwrites[me] = discord.PermissionOverwrite(
        view_channel=True, connect=True, manage_channels=True, move_members=True, send_messages=True
    )
    return overwrites


class VoiceRenameModal(SafeModal, title="📝 Renommer le salon vocal"):
    name: discord.ui.TextInput[Self] = discord.ui.TextInput(
        label="Nouveau nom du salon", placeholder="Ex: Chill Gaming 🎮", max_length=50
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        channel = await owned_channel(interaction)
        await interaction.response.defer(ephemeral=True)
        try:
            # Discord limite à 2 renommages par 10 min ; sans délai, l'appel attendrait.
            async with asyncio.timeout(8):
                await channel.edit(name=self.name.value)
        except TimeoutError as error:
            raise UserError("Discord limite les renommages : réessaie dans quelques minutes.") from error
        await interaction.followup.send(f"✅ Salon renommé en **{self.name.value}** !", ephemeral=True)


class VoiceControlView(SafeView):
    """Vue persistante unique : le salon et son propriétaire sont relus en base."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    async def _set(
        self,
        interaction: discord.Interaction[DinoBot],
        text: str,
        *,
        connect: bool | None = None,
        view_channel: bool | None = None,
        restore: str | None = None,
    ) -> None:
        channel = await owned_channel(interaction)
        await interaction.response.defer(ephemeral=True)
        everyone = channel.guild.default_role
        overwrite = channel.overwrites_for(everyone)
        if connect is not None:
            overwrite.update(connect=connect)
        if view_channel is not None:
            overwrite.update(view_channel=view_channel)
        if restore is not None:
            # Rouvrir signifie revenir au réglage de la catégorie, pas forcer l'accès à tous.
            inherited = channel.category.overwrites_for(everyone) if channel.category else None
            overwrite.update(**{restore: getattr(inherited, restore) if inherited else None})
        await channel.set_permissions(everyone, overwrite=None if overwrite.is_empty() else overwrite)
        await interaction.followup.send(text, ephemeral=True)

    @discord.ui.button(
        label="Verrouiller", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="vc_lock", row=0
    )
    async def lock(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        await self._set(interaction, "🔒 Salon verrouillé !", connect=False)

    @discord.ui.button(
        label="Déverrouiller", style=discord.ButtonStyle.success, emoji="🔓", custom_id="vc_unlock", row=0
    )
    async def unlock(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        await self._set(interaction, "🔓 Salon déverrouillé !", restore="connect")

    @discord.ui.button(
        label="Cacher", style=discord.ButtonStyle.secondary, emoji="👁️", custom_id="vc_hide", row=0
    )
    async def hide(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        await self._set(interaction, "👁️ Salon caché !", view_channel=False)

    @discord.ui.button(
        label="Afficher", style=discord.ButtonStyle.primary, emoji="👀", custom_id="vc_show", row=0
    )
    async def show(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        await self._set(interaction, "👀 Salon affiché !", restore="view_channel")

    @discord.ui.button(
        label="Renommer", style=discord.ButtonStyle.secondary, emoji="📝", custom_id="vc_rename", row=1
    )
    async def rename(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        await owned_channel(interaction)
        await interaction.response.send_modal(VoiceRenameModal())

    @discord.ui.button(
        label="Supprimer", style=discord.ButtonStyle.danger, emoji="🗑️", custom_id="vc_delete", row=1
    )
    async def delete(self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]) -> None:
        channel = await owned_channel(interaction)
        # Répondre avant : l'interaction disparaît avec le salon.
        await interaction.response.send_message("🗑️ Suppression du salon...", ephemeral=True)
        await channel.delete(reason=f"Supprimé par {interaction.user}")
        await voice.forget(interaction.client.db, channel.id)


class VoiceConfigModal(SafeModal, title="🛠️ Configuration de ton salon vocal"):
    name: discord.ui.TextInput[Self] = discord.ui.TextInput(
        label="Nom du salon", placeholder="Ex: Chill avec les gars 🎮", max_length=50
    )
    limit: discord.ui.TextInput[Self] = discord.ui.TextInput(
        label="Limite de membres (0 = illimité)", placeholder="Ex: 5", required=False, max_length=2
    )

    async def on_submit(self, interaction: discord.Interaction[Any]) -> None:
        guild, member = guild_context(interaction)
        db = interaction.client.db
        raw_limit = self.limit.value.strip() or "0"
        if not (raw_limit.isascii() and raw_limit.isdigit()):
            raise UserError("La limite doit être un nombre entre 0 et 99.")
        if member.voice is None or member.voice.channel is None:
            raise UserError("Tu dois être connecté à un salon vocal pour créer ton propre salon !")
        for row in await voice.owned_by(db, guild.id, member.id):
            if guild.get_channel(row.channel_id) is not None:
                raise UserError(f"Tu as déjà un salon : <#{row.channel_id}>")
            await voice.forget(db, row.channel_id)

        await interaction.response.defer(ephemeral=True)
        category = member.voice.channel.category
        channel = await guild.create_voice_channel(
            name=self.name.value,
            category=category,
            user_limit=int(raw_limit),
            overwrites=initial_overwrites(category, member, guild.me),
            reason=f"Salon temporaire de {member}",
        )
        try:
            await voice.register(db, channel.id, guild.id, member.id)
            await member.move_to(channel)
        except Exception as error:
            # Personne n'y entrera : sans ce nettoyage, le salon resterait vide indéfiniment.
            await channel.delete(reason="Création interrompue")
            await voice.forget(db, channel.id)
            if isinstance(error, discord.HTTPException):
                raise UserError("Je n'ai pas pu te déplacer dans ton salon. Réessaie.") from error
            raise
        embed = discord.Embed(
            title="🛠️ Panneau de Contrôle Vocal",
            description=f"Bienvenue {member.mention} dans ton salon **{self.name.value}** !\n\n"
            "Utilise les boutons ci-dessous pour gérer ton salon en temps réel.",
            color=discord.Color.green(),
        )
        await channel.send(embed=embed, view=VoiceControlView())
        await interaction.followup.send(
            f"✅ Ton salon **{self.name.value}** a été créé ! Regarde le chat du vocal pour le contrôler.",
            ephemeral=True,
        )


class VoiceView(SafeView):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Créer mon salon vocal",
        style=discord.ButtonStyle.success,
        emoji="🔊",
        custom_id="create_voice_btn",
    )
    async def create_voice(
        self, interaction: discord.Interaction[DinoBot], _: discord.ui.Button[Self]
    ) -> None:
        await interaction.response.send_modal(VoiceConfigModal())
