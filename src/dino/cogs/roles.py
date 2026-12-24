from __future__ import annotations

import re

import discord
from discord import app_commands
from discord.ext import commands

from dino.core.bot import DinoBot, Interaction, guild_context, text_channel
from dino.core.errors import UserError
from dino.services import audit, guilds
from dino.services.publishing import publish_role_panel, publish_rules
from dino.views.roles import AcceptRulesButton, RoleButton


class Roles(commands.Cog):
    def __init__(self, bot: DinoBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(RoleButton, AcceptRulesButton)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        await guilds.forget_role(self.bot.db, role.guild.id, role.id)

    @app_commands.command(name="role-setup", description="Créer un panneau de rôles avec plusieurs boutons.")
    @app_commands.describe(roles="Mentionne les rôles (ex: @Role1 @Role2)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_roles=True, send_messages=True, embed_links=True)
    async def role_setup(self, interaction: Interaction, roles: str) -> None:
        guild, member = guild_context(interaction)
        found = [guild.get_role(int(role_id)) for role_id in re.findall(r"<@&(\d{1,20})>", roles)]
        if not found or None in found:
            raise UserError("Mentionne au moins un rôle existant de ce serveur.")
        await interaction.response.defer(ephemeral=True)
        await publish_role_panel(
            self.bot, member, text_channel(interaction), [role for role in found if role is not None]
        )
        await audit.record(self.bot.db, guild.id, member.id, "roles.panel", roles)
        await interaction.followup.send("✅ Panneau créé !", ephemeral=True)

    @app_commands.command(description="Afficher le règlement avec Captcha Anti-Bot.")
    @app_commands.describe(role="Le rôle à donner après l'acceptation")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_roles=True, send_messages=True, embed_links=True)
    async def reglement(self, interaction: Interaction, role: discord.Role) -> None:
        guild, member = guild_context(interaction)
        await interaction.response.defer(ephemeral=True)
        await publish_rules(self.bot, member, text_channel(interaction), role)
        await audit.record(self.bot.db, guild.id, member.id, "rules.publish", str(role.id))
        await interaction.followup.send("✅ Règlement publié !", ephemeral=True)


async def setup(bot: DinoBot) -> None:
    await bot.add_cog(Roles(bot))
