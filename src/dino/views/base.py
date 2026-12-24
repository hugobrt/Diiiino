from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine
from functools import wraps
from typing import Any

import discord

from dino.core.bot import DinoBot
from dino.core.errors import handle_interaction_error


class SafeView(discord.ui.View):
    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await handle_interaction_error(interaction, error)


class SafeModal(discord.ui.Modal):
    # discord.py déclare une autre signature sur la classe de base, sans l'utiliser ici.
    async def on_error(  # type: ignore[override]
        self, interaction: discord.Interaction, error: Exception, /
    ) -> None:
        await handle_interaction_error(interaction, error)


def guarded[T](
    callback: Callable[[T, discord.Interaction[DinoBot]], Awaitable[None]],
) -> Callable[[T, discord.Interaction[DinoBot]], Coroutine[Any, Any, None]]:
    """Traitement d'erreurs des DynamicItem, que discord.py ne relie à aucune vue."""

    @wraps(callback)
    async def wrapper(self: T, interaction: discord.Interaction[DinoBot]) -> None:
        try:
            await callback(self, interaction)
        except Exception as error:
            await handle_interaction_error(interaction, error)

    return wrapper
