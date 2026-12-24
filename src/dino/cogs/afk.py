from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.bot import DinoBot, Interaction, guild_context
from dino.core.text import truncate
from dino.services import afk

log = logging.getLogger(__name__)

PREFIX = "[AFK] "
MAX_NICK = 32


class Afk(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot
        # Copie en mémoire de la table : on_message ne doit pas interroger la base.
        self.reasons: dict[tuple[int, int], str] = {}

    async def cog_load(self) -> None:
        for status in await afk.load_all(self.bot.db):
            self.reasons[status.guild_id, status.user_id] = status.reason

    async def _rename(self, member: discord.Member, nick: str | None) -> None:
        try:
            await member.edit(nick=nick, reason="Mode AFK")
        except discord.Forbidden:
            log.debug("Pseudo de %s non modifiable", member.id)
        except discord.HTTPException as error:
            log.warning("Pseudo de %s non modifié : %s", member.id, error)

    @app_commands.command(name="afk", description="Te met en mode AFK (Absent).")
    @app_commands.describe(reason="La raison de ton absence")
    @app_commands.checks.cooldown(2, 30, key=lambda i: (i.guild_id, i.user.id))
    async def set_afk(
        self, interaction: Interaction, reason: app_commands.Range[str, 1, 200] = "Aucune raison"
    ) -> None:
        guild, member = guild_context(interaction)
        previous = member.nick.removeprefix(PREFIX) if member.nick else None
        await afk.save(self.bot.db, guild.id, member.id, reason, previous)
        self.reasons[guild.id, member.id] = reason
        embed = discord.Embed(
            title="💤 Mode AFK Activé",
            description=f"Tu es maintenant AFK.\n**Raison :** {reason}\n\nJe préviendrai ceux qui te "
            "mentionnent. Tu seras de retour dès que tu taperas un message !",
            color=discord.Color.orange(),
        )
        await interaction.response.send_message(embed=embed)
        if not member.display_name.startswith(PREFIX.strip()):
            await self._rename(member, (PREFIX + member.display_name)[:MAX_NICK])

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot:
            return
        guild_id = message.guild.id
        absent = [
            user
            for user in message.mentions
            if user.id != message.author.id and (guild_id, user.id) in self.reasons
        ]
        try:
            if self.reasons.pop((guild_id, message.author.id), None) is not None:
                await self._welcome_back(message)
            for user in absent[:3]:
                embed = discord.Embed(
                    title=truncate(f"💤 {user.display_name} est AFK", 256),
                    description=f"**Raison :** {self.reasons.get((guild_id, user.id), 'Aucune raison')}",
                    color=discord.Color.orange(),
                )
                await message.reply(embed=embed, delete_after=10)
        except discord.HTTPException as error:
            log.warning("Réponse AFK impossible dans %s : %s", message.channel.id, error)

    async def _welcome_back(self, message: discord.Message) -> None:
        assert message.guild is not None  # noqa: S101 — vérifié par l'appelant
        status = await afk.remove(self.bot.db, message.guild.id, message.author.id)
        member = message.author
        if (
            status is not None
            and isinstance(member, discord.Member)
            and member.nick is not None
            and member.nick.startswith(PREFIX)
        ):
            await self._rename(member, status.previous_nick)
        await message.channel.send(
            f"Bon retour {member.mention} ! Ton mode AFK a été désactivé. ✅", delete_after=5
        )


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Afk(bot))
