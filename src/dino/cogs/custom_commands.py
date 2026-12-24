from __future__ import annotations

import logging

import discord
from discord.ext import commands

from dino.core.bot import DinoBot
from dino.services import guilds

log = logging.getLogger(__name__)


class CustomCommands(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot
        self._cooldown = commands.CooldownMapping.from_cooldown(3, 10, commands.BucketType.member)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot or not message.content.startswith("!"):
            return
        words = message.content[1:].split(maxsplit=1)
        name = words[0].lower() if words else ""
        if not guilds.COMMAND_NAME.fullmatch(name):
            return
        bucket = self._cooldown.get_bucket(message)
        if bucket is not None and bucket.update_rate_limit():
            return
        command = await guilds.get_command(self.bot.db, message.guild.id, name)
        if command is None:
            return
        embed = discord.Embed(title=command.title, description=command.description, color=command.color)
        try:
            await message.channel.send(embed=embed)
        except discord.HTTPException as error:
            log.warning("Commande !%s impossible dans %s : %s", name, message.channel.id, error)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(CustomCommands(bot))
