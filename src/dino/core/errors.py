"""Erreurs destinées aux utilisateurs et traitement centralisé."""

from __future__ import annotations

import logging

import discord
from discord import app_commands

log = logging.getLogger(__name__)


class UserError(Exception):
    """Erreur attendue, dont le message peut être montré tel quel à l'utilisateur."""


def user_message(error: BaseException) -> str | None:
    """Message affichable, ou None si l'erreur est imprévue et doit être journalisée."""
    if isinstance(error, app_commands.CommandInvokeError):
        error = error.original
    match error:
        case UserError():
            return str(error)
        case app_commands.CommandOnCooldown():
            return f"Doucement ! Réessaie dans {error.retry_after:.0f} s."
        case app_commands.MissingPermissions():
            return "Tu n'as pas la permission d'utiliser cette commande."
        case app_commands.BotMissingPermissions():
            return "Il me manque des permissions : " + ", ".join(error.missing_permissions)
        case app_commands.NoPrivateMessage():
            return "Cette commande s'utilise sur un serveur."
        case app_commands.CheckFailure():
            return "Tu ne peux pas utiliser cette commande."
        case app_commands.TransformerError():
            return "Valeur invalide."
        case discord.Forbidden():
            return "Discord me refuse cette action : vérifie mes permissions et la position de mon rôle."
        case _:
            return None


async def reply(interaction: discord.Interaction, content: str) -> None:
    """Réponse privée, que l'interaction ait déjà été acquittée ou non."""
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=True)
    else:
        await interaction.response.send_message(content, ephemeral=True)


async def handle_interaction_error(interaction: discord.Interaction, error: BaseException) -> None:
    message = user_message(error)
    if message is None:
        log.error(
            "Erreur imprévue (interaction=%s serveur=%s utilisateur=%s)",
            interaction.id,
            interaction.guild_id,
            interaction.user.id,
            exc_info=error,
        )
        message = f"Une erreur interne est survenue. Référence : `{interaction.id}`"
    try:
        await reply(interaction, f"❌ {message}")
    except discord.HTTPException as failure:
        # Interaction expirée ou salon supprimé : plus personne à prévenir.
        log.warning("Réponse d'erreur impossible (interaction=%s) : %s", interaction.id, failure)
