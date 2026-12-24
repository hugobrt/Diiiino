from __future__ import annotations

import tomllib
from importlib.resources import files

import discord
from discord import app_commands
from discord.ext import commands
from pydantic import BaseModel, Field, HttpUrl

from dino.core.bot import DinoBot, Interaction, guild_context
from dino.core.errors import UserError


class Links(BaseModel):
    social: dict[str, HttpUrl] = {}
    artists: dict[str, dict[str, HttpUrl]] = Field(max_length=25)  # maximum de choix Discord


def load_links() -> Links:
    return Links.model_validate(
        tomllib.loads(files("dino").joinpath("data/links.toml").read_text(encoding="utf-8"))
    )


LINKS = load_links()


def links_embed(
    guild: discord.Guild, title: str, description: str, links: dict[str, HttpUrl], footer: str
) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=discord.Color.purple())
    for name, url in links.items():
        embed.add_field(name=name, value=f"[Voir]({url})", inline=False)
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.set_footer(text=footer)
    return embed


class Social(commands.Cog):
    @app_commands.command(description="Affiche tous les liens des réseaux sociaux de la communauté.")
    @app_commands.checks.cooldown(2, 30, key=lambda i: (i.guild_id, i.user.id))
    async def social(self, interaction: Interaction) -> None:
        guild, _ = guild_context(interaction)
        if not LINKS.social:
            raise UserError("Les réseaux de la communauté ne sont pas encore configurés.")
        embed = links_embed(
            guild,
            "🌐 Réseaux Sociaux de la Communauté",
            "Suis-nous sur nos différentes plateformes pour ne rien rater !",
            LINKS.social,
            "Merci de ton soutien ! ❤️",
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(description="Affiche les liens sociaux des artistes de la communauté.")
    @app_commands.describe(artiste="Choisis l'artiste dont tu veux voir les liens.")
    @app_commands.choices(artiste=[app_commands.Choice(name=name, value=name) for name in LINKS.artists])
    @app_commands.checks.cooldown(2, 30, key=lambda i: (i.guild_id, i.user.id))
    async def rs(self, interaction: Interaction, artiste: app_commands.Choice[str]) -> None:
        guild, _ = guild_context(interaction)
        embed = links_embed(
            guild,
            f"🎨 Réseaux de {artiste.value}",
            f"Retrouve **{artiste.value}** sur ses plateformes !",
            LINKS.artists[artiste.value],
            "Soutiens nos artistes ! ❤️",
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Social())
