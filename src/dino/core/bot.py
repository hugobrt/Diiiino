"""Client Discord et contexte partagé par les modules."""

from __future__ import annotations

import logging
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.errors import handle_interaction_error
from dino.database.engine import Database

log = logging.getLogger(__name__)

EXTENSIONS = tuple(
    f"dino.cogs.{name}"
    for name in (
        "moderation",
        "automod",
        "welcome",
        "roles",
        "tickets",
        "activities",
        "voice",
        "afk",
        "utilities",
        "social",
        "custom_commands",
    )
)

type Interaction = discord.Interaction[DinoBot]


def required_intents() -> discord.Intents:
    """Minimum nécessaire. Deux intents privilégiés, à activer dans le portail développeur :

    - members : accueil des nouveaux membres, hiérarchie des rôles ;
    - message_content : anti-invitations, commandes « ! » et /snipe.
    """
    intents = discord.Intents.none()
    intents.guilds = True
    intents.members = True
    intents.voice_states = True
    intents.guild_messages = True
    intents.message_content = True
    return intents


class DinoTree(app_commands.CommandTree["DinoBot"]):
    async def on_error(
        self, interaction: discord.Interaction[DinoBot], error: app_commands.AppCommandError, /
    ) -> None:
        await handle_interaction_error(interaction, error)


class DinoBot(commands.Bot):
    def __init__(self, db: Database) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned,
            help_command=None,
            intents=required_intents(),
            tree_cls=DinoTree,
            # Par défaut le bot ne peut jamais relayer @everyone ni un rôle.
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
            activity=discord.Activity(type=discord.ActivityType.watching, name="la communauté"),
        )
        self.db = db

    async def setup_hook(self) -> None:
        # Un module qui ne charge pas interrompt le démarrage : mieux vaut un déploiement
        # refusé qu'un bot en ligne sans sa modération.
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        for command in self.tree.get_commands():
            if isinstance(command, app_commands.Command | app_commands.Group):
                command.guild_only = True
        synced = await self.tree.sync()
        log.info("%d modules chargés, %d commandes synchronisées", len(EXTENSIONS), len(synced))

    async def on_message(self, message: discord.Message, /) -> None:
        """Aucune commande textuelle native : évite un CommandNotFound par mention du bot."""

    async def on_ready(self) -> None:
        log.info("Connecté : %s, %d serveur(s)", self.user, len(self.guilds))

    async def on_app_command_completion(
        self,
        interaction: discord.Interaction,
        command: app_commands.Command[Any, ..., Any] | app_commands.ContextMenu,
    ) -> None:
        log.info(
            "Commande /%s (serveur=%s utilisateur=%s)",
            command.qualified_name,
            interaction.guild_id,
            interaction.user.id,
        )


def guild_context(interaction: discord.Interaction) -> tuple[discord.Guild, discord.Member]:
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        raise app_commands.NoPrivateMessage
    return interaction.guild, interaction.user


def text_channel(
    interaction: discord.Interaction,
) -> discord.TextChannel | discord.VoiceChannel | discord.StageChannel | discord.Thread:
    channel = interaction.channel
    if not isinstance(
        channel, discord.TextChannel | discord.VoiceChannel | discord.StageChannel | discord.Thread
    ):
        raise app_commands.NoPrivateMessage
    return channel
