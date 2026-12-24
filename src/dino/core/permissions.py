"""Règles d'autorisation, indépendantes de l'interface (commande, bouton ou dashboard)."""

from __future__ import annotations

import discord

from dino.core.errors import UserError

# Un rôle portant l'une de ces permissions n'est jamais distribué par un bouton.
SENSITIVE = discord.Permissions(
    administrator=True,
    manage_guild=True,
    manage_roles=True,
    manage_channels=True,
    manage_messages=True,
    manage_webhooks=True,
    manage_nicknames=True,
    manage_threads=True,
    manage_events=True,
    manage_expressions=True,
    kick_members=True,
    ban_members=True,
    moderate_members=True,
    mention_everyone=True,
    view_audit_log=True,
    move_members=True,
    mute_members=True,
    deafen_members=True,
)


def ensure_can_moderate(actor: discord.Member, target: discord.Member) -> None:
    guild = actor.guild
    if target.id == actor.id:
        raise UserError("Tu ne peux pas te cibler toi-même.")
    if target.id == guild.owner_id:
        raise UserError("Le propriétaire du serveur ne peut pas être ciblé.")
    if actor.id != guild.owner_id and target.top_role >= actor.top_role:
        raise UserError("Ce membre a un rôle supérieur ou égal au tien.")
    if target.top_role >= guild.me.top_role:
        raise UserError("Ce membre a un rôle supérieur ou égal au mien.")


def ensure_role_is_safe(role: discord.Role) -> None:
    """Contrôle refait à chaque clic : les permissions d'un rôle peuvent changer."""
    if role.is_default() or role.managed:
        raise UserError(f"Le rôle {role.name} ne peut pas être attribué.")
    if role.permissions.value & SENSITIVE.value:
        raise UserError(f"Le rôle {role.name} donne des permissions sensibles : attribution refusée.")
    if role >= role.guild.me.top_role:
        raise UserError(f"Le rôle {role.name} est placé au-dessus du mien.")


def ensure_can_offer_role(actor: discord.Member, role: discord.Role) -> None:
    ensure_role_is_safe(role)
    if not actor.guild_permissions.manage_roles:
        raise UserError("Il te faut la permission « Gérer les rôles ».")
    if actor.id != actor.guild.owner_id and role >= actor.top_role:
        raise UserError(f"Le rôle {role.name} est supérieur ou égal au tien.")
