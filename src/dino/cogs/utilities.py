from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.bot import DinoBot, Interaction, guild_context, text_channel
from dino.core.errors import UserError
from dino.core.text import parse_color, parse_image_url, truncate
from dino.services import audit

SNIPE_LIFETIME = timedelta(minutes=10)
SNIPE_MAX_CHANNELS = 500

ACTIVITY_CHOICES = [
    app_commands.Choice(name="Joue à", value="playing"),
    app_commands.Choice(name="Regarde", value="watching"),
    app_commands.Choice(name="Écoute", value="listening"),
    app_commands.Choice(name="Participe à", value="competing"),
]
ACTIVITY_TYPES = {
    "playing": discord.ActivityType.playing,
    "watching": discord.ActivityType.watching,
    "listening": discord.ActivityType.listening,
    "competing": discord.ActivityType.competing,
}


@dataclass(frozen=True, slots=True)
class DeletedMessage:
    content: str
    author_name: str
    author_avatar: str
    created_at: datetime
    deleted_at: datetime


class Utilities(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot
        # En mémoire seulement : un message supprimé n'a pas à être conservé.
        self.deleted: dict[int, DeletedMessage] = {}

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not message.content:
            return
        self.deleted.pop(message.channel.id, None)
        if len(self.deleted) >= SNIPE_MAX_CHANNELS:
            self.deleted.pop(next(iter(self.deleted)))
        self.deleted[message.channel.id] = DeletedMessage(
            content=message.content,
            author_name=message.author.name,
            author_avatar=message.author.display_avatar.url,
            created_at=message.created_at,
            deleted_at=discord.utils.utcnow(),
        )

    @app_commands.command(description="Vérifie la latence.")
    async def ping(self, interaction: Interaction) -> None:
        await interaction.response.send_message(
            f"🏓 Pong ! Latence : **{round(self.bot.latency * 1000)}ms**.", ephemeral=True
        )

    @app_commands.command(description="Infos sur le serveur.")
    async def serverinfo(self, interaction: Interaction) -> None:
        guild, _ = guild_context(interaction)
        embed = discord.Embed(title=f"Infos sur {guild.name}", color=discord.Color.green())
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.add_field(name="👑 Propriétaire", value=f"<@{guild.owner_id}>")
        embed.add_field(name="👥 Membres", value=guild.member_count)
        embed.add_field(name="💬 Salons", value=len(guild.text_channels))
        embed.add_field(name="🔊 Vocaux", value=len(guild.voice_channels))
        embed.add_field(name="📅 Créé le", value=guild.created_at.strftime("%d/%m/%Y"))
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(description="Infos d'un membre.")
    async def userinfo(self, interaction: Interaction, member: discord.Member | None = None) -> None:
        _, author = guild_context(interaction)
        member = member or author
        embed = discord.Embed(title=f"Infos sur {member.name}", color=member.color)
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="🆔 ID", value=member.id, inline=False)
        embed.add_field(name="📅 Compte créé le", value=member.created_at.strftime("%d/%m/%Y"))
        if member.joined_at:
            embed.add_field(name="📥 A rejoint le", value=member.joined_at.strftime("%d/%m/%Y"))
        roles = [role.mention for role in reversed(member.roles) if not role.is_default()]
        # 40 mentions tiennent dans les 1024 caractères d'un champ.
        shown = " ".join(roles[:40]) + (" …" if len(roles) > 40 else "")
        embed.add_field(name=f"🎭 Rôles ({len(roles)})", value=shown or "Aucun", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(description="Afficher la photo de profil.")
    async def avatar(self, interaction: Interaction, member: discord.Member | None = None) -> None:
        user = member or interaction.user
        embed = discord.Embed(title=f"🖼️ Avatar de {user.name}", color=discord.Color.blue())
        embed.set_image(url=user.display_avatar.url)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(description="Voir le dernier message supprimé (modérateurs).")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def snipe(self, interaction: Interaction) -> None:
        message = self.deleted.get(text_channel(interaction).id)
        if message is None or discord.utils.utcnow() - message.deleted_at > SNIPE_LIFETIME:
            raise UserError("Rien à sniper.")
        embed = discord.Embed(
            description=truncate(message.content, 4096),
            color=discord.Color.orange(),
            timestamp=message.created_at,
        )
        embed.set_author(name=message.author_name, icon_url=message.author_avatar)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(description="Appelle le dinosaure !")
    @app_commands.checks.cooldown(2, 10, key=lambda i: (i.guild_id, i.user.id))
    async def dino(self, interaction: Interaction) -> None:
        await interaction.response.send_message("rawrrrrr 🦖")

    @app_commands.command(description="Faire parler le bot (Admin).")
    @app_commands.describe(message="Le message que le bot doit envoyer")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def say(self, interaction: Interaction, message: app_commands.Range[str, 1, 2000]) -> None:
        guild, member = guild_context(interaction)
        # Un administrateur a déjà le droit de mentionner tout le monde lui-même.
        await text_channel(interaction).send(
            message, allowed_mentions=discord.AllowedMentions(everyone=True, roles=True, users=True)
        )
        await audit.record(self.bot.db, guild.id, member.id, "say", message)
        await interaction.response.send_message("✅ Message envoyé !", ephemeral=True)

    @app_commands.command(description="Changer le statut d'activité du bot (propriétaire du bot).")
    @app_commands.describe(type="Le type d'activité", texte="Le texte de l'activité")
    @app_commands.choices(type=ACTIVITY_CHOICES)
    @app_commands.default_permissions(administrator=True)
    async def status(
        self,
        interaction: Interaction,
        type: app_commands.Choice[str],
        texte: app_commands.Range[str, 1, 128],
    ) -> None:
        if not await self.bot.is_owner(interaction.user):
            raise UserError("Le statut est commun à tous les serveurs : réservé au propriétaire du bot.")
        await self.bot.change_presence(activity=discord.Activity(type=ACTIVITY_TYPES[type.value], name=texte))
        await interaction.response.send_message(
            f"✅ Statut mis à jour : **{type.name} {texte}**", ephemeral=True
        )

    @app_commands.command(description="Créer un message sur-mesure ultime (Admin).")
    @app_commands.describe(
        titre="Titre",
        description="Texte du message",
        couleur="Code hex (ex: #FF0000)",
        image="URL https de l'image (optionnel)",
        miniature="URL https de la miniature (optionnel)",
        footer="Pied de page (optionnel)",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def embed(
        self,
        interaction: Interaction,
        titre: app_commands.Range[str, 1, 256],
        description: app_commands.Range[str, 1, 3000],
        couleur: str = "#5865F2",
        image: str | None = None,
        miniature: str | None = None,
        footer: app_commands.Range[str, 1, 1000] | None = None,
    ) -> None:
        guild, member = guild_context(interaction)
        embed = discord.Embed(title=titre, description=description, color=parse_color(couleur))
        embed.set_image(url=parse_image_url(image))
        embed.set_thumbnail(url=parse_image_url(miniature))
        if footer:
            embed.set_footer(text=footer)
        embed.set_author(name=member.name, icon_url=member.display_avatar.url)
        await text_channel(interaction).send(embed=embed)
        await audit.record(self.bot.db, guild.id, member.id, "embed", titre)
        await interaction.response.send_message("✅ Ton embed a été envoyé !", ephemeral=True)

    @app_commands.command(description="Prise en charge ticket")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def hld(self, interaction: Interaction) -> None:
        guild, member = guild_context(interaction)
        handled = discord.Embed(
            description=f"**Ticket handled by:** {member.mention}", color=discord.Color.blue()
        )
        handled.set_author(name=member.name, icon_url=member.display_avatar.url)
        delay = discord.Embed(
            description="**Demande traitée sous 24h maximum**\n"
            "Merci de patienter pendant que le staff examine votre requête.",
            color=discord.Color.gold(),
        )
        delay.set_author(name=guild.name, icon_url=guild.icon.url if guild.icon else None)
        await text_channel(interaction).send(embeds=[handled, delay])
        await interaction.response.send_message("✅ Messages de prise en charge envoyés !", ephemeral=True)

    @app_commands.command(description="Souhaite la bienvenue à un membre de la Dinocore.")
    @app_commands.describe(member="Le membre à accueillir")
    @app_commands.checks.cooldown(2, 60, key=lambda i: (i.guild_id, i.user.id))
    async def bv(self, interaction: Interaction, member: discord.Member) -> None:
        await text_channel(interaction).send(
            f"{member.mention}, bienvenue dans la dinocore, en tant que représentant de la dinocore "
            "mon équipe et moi même te souhaitons la bienvenue"
        )
        await interaction.response.send_message("✅ Message de bienvenue envoyé !", ephemeral=True)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Utilities(bot))
