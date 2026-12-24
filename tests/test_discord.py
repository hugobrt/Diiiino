from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest
from discord import app_commands

from dino.cogs.afk import Afk
from dino.core.bot import DinoBot
from dino.core.errors import handle_interaction_error
from dino.database.models import ActivityKind, ActivityStatus
from dino.services import activities, guilds, moderation, tickets, voice
from dino.services.publishing import publish_role_panel
from dino.tasks.scheduler import Scheduler
from dino.views.roles import AcceptRulesButton, CaptchaSquare, CaptchaView, RoleButton
from dino.views.tickets import CloseTicketView, ConfirmCloseView, TicketView
from dino.views.voice import VoiceConfigModal, VoiceControlView, initial_overwrites
from tests import factories as f
from tests.test_services import expire, reload

EXPECTED = {
    *(
        "mod " + n
        for n in ["kick", "ban", "mute", "clear", "warn", "warnings", "unwarn", "lock", "unlock", "slowmode"]
    ),
    *["ticket-setup", "role-setup", "reglement", "giveaway", "sondage", "rappel", "voice-setup", "afk"],
    *[
        "ping",
        "serverinfo",
        "userinfo",
        "avatar",
        "snipe",
        "dino",
        "say",
        "status",
        "embed",
        "hld",
        "bv",
        "social",
        "rs",
    ],
}


def command(bot: DinoBot, name: str) -> app_commands.Command[Any, ..., Any]:
    found = next(c for c in bot.tree.walk_commands() if c.qualified_name == name)
    assert isinstance(found, app_commands.Command)
    return found


async def allowed(bot: DinoBot, name: str, user_id: int) -> bool:
    try:
        return await command(bot, name)._check_can_run(f.make_interaction(bot, f.make_guild(), user_id))
    except app_commands.CheckFailure:
        return False


async def test_all_original_commands_exist_and_are_guild_only(bot: DinoBot) -> None:
    names = {c.qualified_name for c in bot.tree.walk_commands() if isinstance(c, app_commands.Command)}
    assert names == EXPECTED
    for top in bot.tree.get_commands():
        assert top.to_dict(bot.tree)["dm_permission"] is False


async def test_intents_are_minimal() -> None:
    from dino.core.bot import required_intents

    intents = required_intents()
    assert intents.members and intents.message_content
    assert not intents.presences


@pytest.mark.parametrize("name", ["mod kick", "mod ban", "mod clear", "mod lock", "mod slowmode"])
async def test_timeout_permission_does_not_grant_other_moderation(bot: DinoBot, name: str) -> None:
    assert not await allowed(bot, name, f.MODERATOR)
    assert await allowed(bot, name, f.ADMIN)


@pytest.mark.parametrize(
    "name", ["mod mute", "mod warn", "say", "embed", "hld", "snipe", "giveaway", "role-setup", "reglement"]
)
async def test_members_cannot_run_admin_commands(bot: DinoBot, name: str) -> None:
    assert not await allowed(bot, name, f.MEMBER)


async def test_mute_respects_hierarchy(bot: DinoBot) -> None:
    guild = f.make_guild()
    cog: Any = bot.get_cog("Moderation")
    with patch.object(discord.Member, "timeout", AsyncMock()) as timeout:
        with pytest.raises(Exception, match="supérieur"):
            await cog.mute.callback(
                cog, f.make_interaction(bot, guild, f.MODERATOR), f.member(guild, f.ADMIN), 5
            )
        timeout.assert_not_called()
        await cog.mute.callback(
            cog, f.make_interaction(bot, guild, f.MODERATOR), f.member(guild, f.MEMBER), 5
        )
        timeout.assert_awaited_once()


async def test_unlock_restores_previous_state(bot: DinoBot) -> None:
    guild = f.make_guild()
    cog: Any = bot.get_cog("Moderation")
    with patch.object(discord.TextChannel, "set_permissions", AsyncMock()) as setter:
        await cog.lock.callback(cog, f.make_interaction(bot, guild, f.ADMIN))
        assert setter.call_args.kwargs["overwrite"].send_messages is False
        await cog.unlock.callback(cog, f.make_interaction(bot, guild, f.ADMIN))
        assert setter.call_args.kwargs["overwrite"] is None  # neutre, et non « autorisé »
    assert await moderation.get_lock(bot.db, f.CHANNEL) is None


async def test_role_button_requires_registration_and_safe_role(bot: DinoBot) -> None:
    guild = f.make_guild()
    with patch.object(discord.Member, "add_roles", AsyncMock()) as add:
        interaction = f.make_interaction(bot, guild, f.MEMBER)
        await RoleButton(f.ROLE_PLAIN).callback(interaction)
        assert "plus valide" in f.said(interaction)
        # Même enregistré, un rôle devenu sensible est refusé au clic.
        await guilds.allow_roles(bot.db, guild.id, [f.ROLE_PLAIN, f.ROLE_SENSITIVE, f.ROLE_ADMIN], 1)
        for role_id in (f.ROLE_SENSITIVE, f.ROLE_ADMIN):
            interaction = f.make_interaction(bot, guild, f.MEMBER)
            await RoleButton(role_id).callback(interaction)
            assert "sensibles" in f.said(interaction)
        add.assert_not_called()
        await RoleButton(f.ROLE_PLAIN).callback(f.make_interaction(bot, guild, f.MEMBER))
        add.assert_awaited_once()


async def test_role_panel_refuses_sensitive_role(bot: DinoBot) -> None:
    guild = f.make_guild()
    channel = MagicMock(send=AsyncMock())
    admin = f.member(guild, f.ADMIN)
    with pytest.raises(Exception, match="sensibles"):
        await publish_role_panel(
            bot, admin, channel, [f.role(guild, f.ROLE_PLAIN), f.role(guild, f.ROLE_ADMIN)]
        )
    channel.send.assert_not_called()
    assert not await guilds.is_role_allowed(bot.db, guild.id, f.ROLE_PLAIN)
    await publish_role_panel(bot, admin, channel, [f.role(guild, f.ROLE_PLAIN)] * 2)
    view = channel.send.call_args.kwargs["view"]
    # Identifiant inchangé : les anciens panneaux refonctionnent une fois le rôle enregistré.
    assert [item.custom_id for item in view.children] == [f"rr_{f.ROLE_PLAIN}"]


async def test_captcha(bot: DinoBot) -> None:
    guild = f.make_guild()
    await guilds.allow_roles(bot.db, guild.id, [f.ROLE_PLAIN], 1)
    interaction = f.make_interaction(bot, guild, f.MEMBER)
    await AcceptRulesButton(f.ROLE_PLAIN).callback(interaction)
    assert isinstance(interaction.response.send_message.call_args.kwargs["view"], CaptchaView)
    with patch.object(discord.Member, "add_roles", AsyncMock()) as add:
        for correct in (False, True):
            view = CaptchaView(f.ROLE_PLAIN)
            square = next(s for s in view.children if isinstance(s, CaptchaSquare) and s.correct is correct)
            await square.callback(f.make_interaction(bot, guild, f.MEMBER))
            assert add.await_count == int(correct)


async def test_ticket_lifecycle(bot: DinoBot) -> None:
    guild = f.make_guild()
    channel = guild.get_channel(f.STAFF_CHANNEL)
    assert isinstance(channel, discord.TextChannel)
    opener = TicketView().open_ticket
    with (
        patch.object(discord.Guild, "create_text_channel", AsyncMock(return_value=channel)) as create,
        patch.object(discord.TextChannel, "send", AsyncMock()),
        patch.object(discord.TextChannel, "delete", AsyncMock()) as delete,
        patch("dino.views.tickets.asyncio.sleep", AsyncMock()),
    ):
        await opener.callback(f.make_interaction(bot, guild, f.MEMBER))
        overwrites = create.call_args.kwargs["overwrites"]
        assert overwrites[guild.default_role].view_channel is False
        with pytest.raises(Exception, match="déjà un ticket"):
            await opener.callback(f.make_interaction(bot, guild, f.MEMBER))
        assert create.await_count == 1

        with pytest.raises(Exception, match="Seuls l'auteur"):
            await CloseTicketView().close_ticket.callback(f.make_interaction(bot, guild, f.OTHER, channel))
        await CloseTicketView().close_ticket.callback(f.make_interaction(bot, guild, f.MEMBER, channel))
        delete.assert_not_called()  # confirmation demandée d'abord
        await ConfirmCloseView().confirm.callback(f.make_interaction(bot, guild, f.MEMBER, channel))
        delete.assert_awaited_once()
    assert await tickets.find_open(bot.db, guild.id, f.MEMBER) is None


async def test_failed_ticket_creation_frees_the_slot(bot: DinoBot) -> None:
    guild = f.make_guild()
    failure = AsyncMock(side_effect=f.http_error(discord.Forbidden, 403))
    with patch.object(discord.Guild, "create_text_channel", failure), pytest.raises(discord.Forbidden):
        await TicketView().open_ticket.callback(f.make_interaction(bot, guild, f.MEMBER))
    assert await tickets.find_open(bot.db, guild.id, f.MEMBER) is None


# --- Planificateur ------------------------------------------------------------------------


async def due(bot: DinoBot, kind: ActivityKind, title: str = "Lot") -> int:
    activity = await activities.create(
        bot.db,
        kind=kind,
        guild_id=f.GUILD,
        channel_id=f.CHANNEL,
        creator_id=f.MEMBER,
        title=title,
        message_id=900,
        duration=timedelta(hours=1),
    )
    if kind is ActivityKind.GIVEAWAY:
        for user in (f.MEMBER, f.OTHER):
            await activities.join(bot.db, 900, user, kind)
    await expire(bot.db, activity.id)
    return activity.id


async def test_giveaway_retry_keeps_the_same_winner(bot: DinoBot) -> None:
    guild = f.make_guild()
    activity_id = await due(bot, ActivityKind.GIVEAWAY)
    scheduler = Scheduler(bot)
    edit = AsyncMock()
    reply = AsyncMock(side_effect=[f.http_error(discord.DiscordServerError, 500), None])
    with (
        patch.object(bot, "get_guild", return_value=guild),
        patch.object(discord.Guild, "fetch_member", AsyncMock()),
        patch.object(discord.PartialMessage, "edit", edit),
        patch.object(discord.PartialMessage, "reply", reply),
    ):
        await scheduler.run_once()
        winner = (await reload(bot.db, activity_id)).winner_id
        assert winner in (f.MEMBER, f.OTHER)
        await expire(bot.db, activity_id)
        await scheduler.run_once()
    assert f"<@{winner}>" in reply.call_args.args[0]
    activity = await reload(bot.db, activity_id)
    assert (activity.status, activity.winner_id) == (ActivityStatus.CLOSED, winner)


async def test_giveaway_skips_members_who_left(bot: DinoBot) -> None:
    activity_id = await due(bot, ActivityKind.GIVEAWAY)
    gone = AsyncMock(side_effect=f.http_error(discord.NotFound, 404))
    edit = AsyncMock()
    with (
        patch.object(bot, "get_guild", return_value=f.make_guild()),
        patch.object(discord.Guild, "fetch_member", gone),
        patch.object(discord.PartialMessage, "edit", edit),
    ):
        await Scheduler(bot).run_once()
    assert "Aucun participant" in edit.call_args.kwargs["content"]
    assert (await reload(bot.db, activity_id)).status == ActivityStatus.CLOSED


async def test_reminder_only_mentions_its_author(bot: DinoBot) -> None:
    await due(bot, ActivityKind.REMINDER, "@everyone")
    with (
        patch.object(bot, "get_guild", return_value=f.make_guild()),
        patch.object(discord.TextChannel, "send", AsyncMock()) as send,
    ):
        await Scheduler(bot).run_once()
    mentions = send.call_args.kwargs["allowed_mentions"].to_dict()
    assert mentions == {"parse": [], "users": [f.MEMBER], "replied_user": True}


async def test_deleted_channel_stops_retries(bot: DinoBot) -> None:
    activity_id = await due(bot, ActivityKind.REMINDER)
    with patch.object(bot, "get_guild", return_value=None):
        await Scheduler(bot).run_once()
    assert (await reload(bot.db, activity_id)).status == ActivityStatus.FAILED


async def test_scheduler_survives_database_failure(bot: DinoBot) -> None:
    scheduler = Scheduler(bot)
    with patch.object(scheduler, "run_once", AsyncMock(side_effect=OSError("base injoignable"))):
        await scheduler.loop.coro(scheduler)


# --- Vocal --------------------------------------------------------------------------------


def voice_channel(guild: discord.Guild) -> discord.VoiceChannel:
    channel = guild.get_channel(f.VOICE)
    assert isinstance(channel, discord.VoiceChannel)
    return channel


async def test_private_category_stays_private() -> None:
    guild = f.make_guild()
    category = voice_channel(guild).category
    overwrites = initial_overwrites(category, f.member(guild, f.MEMBER), guild.me)
    assert overwrites[guild.default_role].view_channel is False


async def test_voice_panel_survives_restart_and_checks_owner(bot: DinoBot) -> None:
    guild = f.make_guild()
    channel = voice_channel(guild)
    await voice.register(bot.db, channel.id, guild.id, f.MEMBER)
    view = VoiceControlView()  # vue neuve, comme après un redémarrage
    assert view.is_persistent()
    with patch.object(discord.VoiceChannel, "set_permissions", AsyncMock()) as setter:
        with pytest.raises(Exception, match="propriétaire"):
            await view.lock.callback(f.make_interaction(bot, guild, f.OTHER, channel))
        setter.assert_not_called()
        await view.lock.callback(f.make_interaction(bot, guild, f.MEMBER, channel))
        assert setter.call_args.kwargs["overwrite"].connect is False
        # « Afficher » dans une catégorie privée revient à privé.
        await view.show.callback(f.make_interaction(bot, guild, f.MEMBER, channel))
        assert setter.call_args.kwargs["overwrite"].view_channel is False


async def test_voice_channel_removed_when_owner_cannot_be_moved(bot: DinoBot) -> None:
    guild = f.make_guild()
    channel = voice_channel(guild)
    interaction = f.make_interaction(bot, guild, f.MEMBER)
    modal = VoiceConfigModal()
    modal.name._value, modal.limit._value = "Chill", "5"
    with (
        patch.object(discord.Member, "voice", MagicMock(channel=channel)),
        patch.object(discord.Guild, "create_voice_channel", AsyncMock(return_value=channel)),
        patch.object(
            discord.Member, "move_to", AsyncMock(side_effect=f.http_error(discord.HTTPException, 400))
        ),
        patch.object(discord.VoiceChannel, "delete", AsyncMock()) as delete,
        pytest.raises(Exception, match="déplacer"),
    ):
        await modal.on_submit(interaction)
    delete.assert_awaited_once()
    assert await voice.get(bot.db, channel.id) is None


async def test_orphan_voice_channels_are_cleaned_on_ready(bot: DinoBot) -> None:
    guild = f.make_guild()
    await voice.register(bot.db, f.VOICE, guild.id, f.MEMBER)
    await voice.register(bot.db, 99999, guild.id, f.OTHER)
    cog: Any = bot.get_cog("TempVoice")
    with (
        patch.object(bot, "get_guild", return_value=guild),
        patch.object(discord.VoiceChannel, "delete", AsyncMock()) as delete,
    ):
        await cog.on_ready()
    delete.assert_awaited_once()
    assert not await voice.all_channels(bot.db)


# --- Messages -----------------------------------------------------------------------------


def message(guild: discord.Guild, author: int, content: str, mentions: list[int] | None = None) -> MagicMock:
    result = MagicMock(spec=discord.Message, content=content, guild=guild)
    result.author = f.member(guild, author)
    result.mentions = [f.member(guild, user) for user in mentions or []]
    channel = guild.get_channel(f.CHANNEL)
    assert channel is not None
    result.channel = MagicMock(id=f.CHANNEL, send=AsyncMock(), permissions_for=channel.permissions_for)
    result.delete, result.reply = AsyncMock(), AsyncMock()
    return result


async def test_automod_deletes_invites_even_after_edit(bot: DinoBot) -> None:
    guild = f.make_guild()
    cog: Any = bot.get_cog("AutoMod")
    edited = message(guild, f.MEMBER, "viens discord.gg/abc")
    await cog.on_raw_message_edit(MagicMock(message=edited))
    edited.delete.assert_awaited_once()
    staff = message(guild, f.ADMIN, "discord.gg/abc")
    await cog.on_message(staff)
    staff.delete.assert_not_called()


async def test_afk_is_per_guild_and_persistent(bot: DinoBot) -> None:
    guild = f.make_guild()
    cog: Any = bot.get_cog("Afk")
    with patch.object(discord.Member, "edit", AsyncMock()) as edit:
        await cog.set_afk.callback(cog, f.make_interaction(bot, guild, f.MEMBER), "pause")
        assert edit.call_args.kwargs["nick"] == f"[AFK] user{f.MEMBER}"
        fresh: Any = Afk(bot)  # redémarrage
        await fresh.cog_load()
        assert fresh.reasons == {(guild.id, f.MEMBER): "pause"}
        ping = message(guild, f.OTHER, "hé", [f.MEMBER])
        await fresh.on_message(ping)
        ping.reply.assert_awaited_once()
        back = message(guild, f.MEMBER, "re")
        await fresh.on_message(back)
        back.channel.send.assert_awaited_once()
    assert not fresh.reasons


async def test_custom_command_reply_and_cooldown(bot: DinoBot) -> None:
    guild = f.make_guild()
    await guilds.save_command(bot.db, guild.id, "stream", "Titre", "Texte", "#00FF00")
    cog: Any = bot.get_cog("CustomCommands")
    call = message(guild, f.MEMBER, "!Stream maintenant")
    call.created_at, call.edited_at = discord.utils.utcnow(), None
    for _ in range(5):
        await cog.on_message(call)
    assert call.channel.send.await_count == 3
    await cog.on_message(message(guild, f.OTHER, "!"))


# --- Erreurs ------------------------------------------------------------------------------


async def test_unexpected_error_hides_details_and_expired_interaction_is_tolerated(bot: DinoBot) -> None:
    interaction = f.make_interaction(bot, f.make_guild(), f.MEMBER)
    await handle_interaction_error(interaction, RuntimeError("mot de passe"))
    assert "mot de passe" not in f.said(interaction) and "Référence" in f.said(interaction)
    interaction.response.send_message.side_effect = f.http_error(discord.NotFound, 404)
    await handle_interaction_error(interaction, RuntimeError("x"))


async def test_concurrent_role_clicks_do_not_block(bot: DinoBot) -> None:
    guild = f.make_guild()
    await guilds.allow_roles(bot.db, guild.id, [f.ROLE_PLAIN], 1)
    with patch.object(discord.Member, "add_roles", AsyncMock()) as add:
        clicks = [
            RoleButton(f.ROLE_PLAIN).callback(f.make_interaction(bot, guild, f.MEMBER)) for _ in range(40)
        ]
        await asyncio.wait_for(asyncio.gather(*clicks), 10)
    assert add.await_count == 40
