from __future__ import annotations

import logging

import discord
from discord.ext import commands

from dino.core.bot import DinoBot
from dino.services import guilds

log = logging.getLogger(__name__)


def welcome_embed(member: discord.Member, template: str, image: str | None) -> discord.Embed:
    count = member.guild.member_count or 0
    embed = discord.Embed(
        title="🎉 Nouveau Membre !",
        description=guilds.render_welcome(
            template, user=member.mention, server=member.guild.name, count=count
        ),
        color=discord.Color.dark_green(),
    )
    if image:
        embed.set_image(url=image)
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text=f"Nous sommes désormais {count} membres !")
    return embed


class Welcome(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        settings = await guilds.get_settings(self.bot.db, member.guild.id)
        if settings is None or settings.welcome_channel_id is None:
            return
        channel = member.guild.get_channel(settings.welcome_channel_id)
        if not isinstance(channel, discord.TextChannel):
            return
        embed = welcome_embed(
            member, settings.welcome_message or guilds.DEFAULT_WELCOME, settings.welcome_image
        )
        try:
            await channel.send(content=member.mention, embed=embed)
        except discord.HTTPException as error:
            log.warning("Accueil impossible (serveur=%s) : %s", member.guild.id, error)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Welcome(bot))
