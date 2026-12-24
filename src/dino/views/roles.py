from __future__ import annotations

import re
import secrets
from typing import Any, Self

import discord

from dino.core.bot import DinoBot, guild_context
from dino.core.errors import UserError
from dino.core.permissions import ensure_role_is_safe
from dino.services import guilds
from dino.views.base import SafeView, guarded


async def authorized_role(interaction: discord.Interaction[DinoBot], role_id: int) -> discord.Role:
    """Rôle attribuable au moment du clic : enregistré par un admin et toujours sans danger."""
    guild, _ = guild_context(interaction)
    role = guild.get_role(role_id)
    if role is None:
        raise UserError("Ce rôle n'existe plus.")
    if not await guilds.is_role_allowed(interaction.client.db, guild.id, role_id):
        raise UserError("Ce panneau n'est plus valide : un administrateur doit le republier.")
    ensure_role_is_safe(role)
    return role


class RoleButton(discord.ui.DynamicItem[discord.ui.Button[Any]], template=r"rr_(?P<role>\d{1,20})"):
    def __init__(self, role_id: int, label: str | None = None) -> None:
        super().__init__(
            discord.ui.Button(label=label, style=discord.ButtonStyle.primary, custom_id=f"rr_{role_id}")
        )
        self.role_id = role_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str], /
    ) -> Self:
        return cls(int(match["role"]))

    @guarded
    async def callback(  # type: ignore[override]
        self, interaction: discord.Interaction[DinoBot]
    ) -> None:
        _, member = guild_context(interaction)
        role = await authorized_role(interaction, self.role_id)
        await interaction.response.defer(ephemeral=True, thinking=True)
        if role in member.roles:
            await member.remove_roles(role, reason="Panneau de rôles")
            text = f"❌ Le rôle **{role.name}** t'a été retiré."
        else:
            await member.add_roles(role, reason="Panneau de rôles")
            text = f"✅ Le rôle **{role.name}** t'a été attribué."
        await interaction.followup.send(text, ephemeral=True)


class AcceptRulesButton(
    discord.ui.DynamicItem[discord.ui.Button[Any]], template=r"accept_rules_(?P<role>\d{1,20})"
):
    def __init__(self, role_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="J'accepte le règlement",
                style=discord.ButtonStyle.success,
                emoji="✅",
                custom_id=f"accept_rules_{role_id}",
            )
        )
        self.role_id = role_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str], /
    ) -> Self:
        return cls(int(match["role"]))

    @guarded
    async def callback(  # type: ignore[override]
        self, interaction: discord.Interaction[DinoBot]
    ) -> None:
        _, member = guild_context(interaction)
        role = await authorized_role(interaction, self.role_id)
        if role in member.roles:
            raise UserError("Tu as déjà accepté le règlement !")
        embed = discord.Embed(
            title="🤖 Vérification Anti-Bot",
            description="Pour valider ton accès au serveur, prouve que tu es humain.\n"
            "### **Clique sur le carré VERT 🟩**",
            color=discord.Color.orange(),
        )
        embed.set_footer(text="Si tu te trompes, tu devras recommencer.")
        await interaction.response.send_message(embed=embed, view=CaptchaView(role.id), ephemeral=True)


class CaptchaView(SafeView):
    """Frein aux robots simples ; ne remplace pas la vérification intégrée de Discord."""

    def __init__(self, role_id: int) -> None:
        super().__init__(timeout=60)
        self.role_id = role_id
        self.answer = secrets.randbelow(9)
        for index in range(9):
            self.add_item(CaptchaSquare(index, correct=index == self.answer))


class CaptchaSquare(discord.ui.Button[CaptchaView]):
    def __init__(self, index: int, *, correct: bool) -> None:
        # custom_id laissé aléatoire : il ne révèle pas la bonne réponse.
        super().__init__(emoji="🟩" if correct else "🟥", row=index // 3)
        self.correct = correct

    async def callback(self, interaction: discord.Interaction[Any]) -> None:
        if self.view is None:
            return
        self.view.stop()
        if not self.correct:
            embed = discord.Embed(
                description="❌ **Perdu !** Tu as cliqué sur un carré rouge. "
                "Clique à nouveau sur le bouton du règlement pour réessayer.",
                color=discord.Color.red(),
            )
            await interaction.response.edit_message(embed=embed, view=None)
            return
        _, member = guild_context(interaction)
        role = await authorized_role(interaction, self.view.role_id)
        await member.add_roles(role, reason="Règlement accepté")
        embed = discord.Embed(
            description="✅ **Vérification réussie !** Tu as maintenant accès au serveur. 🎉",
            color=discord.Color.green(),
        )
        await interaction.response.edit_message(embed=embed, view=None)
