"""Exécution des échéances : fin des giveaways et sondages, envoi des rappels."""

from __future__ import annotations

import logging
import secrets

import discord
from discord.ext import tasks

from dino.core.bot import DinoBot
from dino.core.text import truncate
from dino.database.models import Activity, ActivityKind
from dino.services import activities

log = logging.getLogger(__name__)

type Channel = discord.TextChannel | discord.VoiceChannel | discord.StageChannel | discord.Thread


class TargetGone(Exception):
    """Serveur, salon ou message définitivement disparu : inutile de réessayer."""


class Scheduler:
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot

    def start(self) -> None:
        self.loop.start()

    def stop(self) -> None:
        self.loop.cancel()

    @tasks.loop(seconds=5)
    async def loop(self) -> None:
        try:
            await self.run_once()
        except Exception:
            # Base momentanément indisponible : la boucle doit survivre et réessayer.
            log.exception("Échec d'un passage du planificateur")

    @loop.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    async def run_once(self) -> None:
        for activity in await activities.claim_due(self.bot.db):
            await self._process(activity)

    async def _process(self, activity: Activity) -> None:
        try:
            match activity.kind:
                case ActivityKind.GIVEAWAY:
                    await self._finish_giveaway(activity)
                case ActivityKind.POLL:
                    await self._finish_poll(activity)
                case ActivityKind.REMINDER:
                    await self._send_reminder(activity)
                case _:
                    raise TargetGone(f"type sans échéance : {activity.kind}")
        except Exception as error:
            permanent = isinstance(error, TargetGone | discord.NotFound | discord.Forbidden)
            retried = await activities.retry_or_fail(self.bot.db, activity, permanent=permanent)
            log.warning(
                "Activité %s (%s) en échec, tentative %d, %s",
                activity.id,
                activity.kind,
                activity.attempts,
                "replanifiée" if retried else "abandonnée",
                exc_info=error,
            )
        else:
            await activities.finish(self.bot.db, activity.id)

    async def _channel(self, activity: Activity) -> Channel:
        guild = self.bot.get_guild(activity.guild_id)
        if guild is None:
            raise TargetGone("serveur introuvable")
        if guild.unavailable:
            raise RuntimeError("serveur momentanément indisponible")
        channel = guild.get_channel_or_thread(activity.channel_id)
        if channel is None:
            # Un fil archivé n'est pas en cache.
            channel = await guild.fetch_channel(activity.channel_id)
        if not isinstance(
            channel, discord.TextChannel | discord.VoiceChannel | discord.StageChannel | discord.Thread
        ):
            raise TargetGone("type de salon inattendu")
        return channel

    async def _pick_winner(self, activity: Activity, guild: discord.Guild) -> int | None:
        if activity.winner_id is not None:
            return activity.winner_id
        candidates = list(await activities.participants(self.bot.db, activity.id))
        while candidates:
            user_id = candidates.pop(secrets.randbelow(len(candidates)))
            try:
                await guild.fetch_member(user_id)
            except discord.NotFound:
                continue  # A quitté le serveur.
            await activities.set_winner(self.bot.db, activity.id, user_id)
            return user_id
        return None

    async def _finish_giveaway(self, activity: Activity) -> None:
        channel = await self._channel(activity)
        message = channel.get_partial_message(activity.message_id or 0)
        winner_id = await self._pick_winner(activity, channel.guild)
        if winner_id is None:
            await message.edit(
                content="🎉 Giveaway terminé ! Aucun participant éligible.", embed=None, view=None
            )
            return
        await message.edit(
            content=f"🎉 Giveaway terminé !\nFélicitations à <@{winner_id}> qui remporte "
            f"**{activity.title}** !",
            embed=None,
            view=None,
        )
        # Une modification ne notifie personne : l'annonce est un nouveau message.
        await message.reply(f"🎉 Bravo <@{winner_id}>, tu remportes **{activity.title}** !")

    async def _finish_poll(self, activity: Activity) -> None:
        channel = await self._channel(activity)
        message = await channel.fetch_message(activity.message_id or 0)
        votes = {str(r.emoji): r.count - int(r.me) for r in message.reactions}
        embed = discord.Embed(
            title="📊 Sondage Terminé !",
            description=f"**{activity.title}**\n\n{poll_result(votes.get('✅', 0), votes.get('❌', 0))}",
            color=discord.Color.red(),
        )
        await message.edit(embed=embed)
        await message.reply("Le sondage est terminé, voici les résultats !")

    async def _send_reminder(self, activity: Activity) -> None:
        channel = await self._channel(activity)
        await channel.send(
            f"⏰ <@{activity.creator_id}> ! Il est l'heure de : **{truncate(activity.title, 1500)}** !",
            allowed_mentions=discord.AllowedMentions(
                everyone=False, roles=False, users=[discord.Object(activity.creator_id)]
            ),
        )


def poll_result(yes: int, no: int) -> str:
    if yes > no:
        return f"✅ Oui gagne avec {yes} votes ! (Contre {no})"
    if no > yes:
        return f"❌ Non gagne avec {no} votes ! (Contre {yes})"
    return f"🤝 Égalité parfaite ! ({yes} votes chacun)"
