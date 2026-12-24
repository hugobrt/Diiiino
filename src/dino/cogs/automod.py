from __future__ import annotations

import logging
import re

import discord
from discord.ext import commands

from dino.core.bot import DinoBot

log = logging.getLogger(__name__)

INVITE = re.compile(r"(?:discord\.gg|discord(?:app)?\.com\s*/\s*invite)\s*/\s*[\w-]+", re.IGNORECASE)


def contains_invite(content: str) -> bool:
    return INVITE.search(content.replace("\\", "")) is not None


class AutoMod(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        await self._check(message)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        # Version « raw » : couvre aussi les messages sortis du cache.
        await self._check(payload.message)

    async def _check(self, message: discord.Message) -> None:
        author = message.author
        if message.guild is None or author.bot or not contains_invite(message.content):
            return
        if isinstance(author, discord.Member) and message.channel.permissions_for(author).manage_messages:
            return
        try:
            await message.delete()
            await message.channel.send(
                f"🚫 {author.mention}, la publicité pour les serveurs Discord est interdite !",
                delete_after=5,
            )
        except discord.NotFound:
            return
        except discord.Forbidden:
            log.warning("Anti-invitations sans permission dans le salon %s", message.channel.id)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(AutoMod(bot))
