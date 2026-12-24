from __future__ import annotations

import logging

import discord
import pytest
from pydantic import ValidationError

from dino.cogs.automod import contains_invite
from dino.cogs.social import load_links
from dino.config import Settings, normalize_database_url
from dino.core import permissions
from dino.core.errors import UserError, user_message
from dino.core.logging import RedactingFormatter
from dino.core.text import parse_color, parse_image_url, truncate
from dino.services.guilds import normalize_command_name, render_welcome
from dino.services.publishing import mention_chunks
from dino.tasks.scheduler import poll_result
from tests import factories as f

TOKEN = "aaa.bbb.secret-token"


def settings(**values: object) -> Settings:
    base = {"discord_token": TOKEN, "database_url": "postgres://u:p@h/db"}
    return Settings(_env_file=None, **(base | values))  # type: ignore[arg-type,call-arg]


def test_database_url_is_adapted_to_asyncpg() -> None:
    url = normalize_database_url("postgres://u:p%40ss@host:5432/db?sslmode=require")
    assert url == "postgresql+asyncpg://u:p%40ss@host:5432/db?ssl=require"
    with pytest.raises(ValueError):
        normalize_database_url("sqlite:///x.db")


def test_invalid_configuration_never_prints_secrets() -> None:
    with pytest.raises(ValidationError) as caught:
        settings(discord_token="jeton-secret-malforme", discord_client_secret="autre-secret")
    assert "secret-malforme" not in str(caught.value)
    with pytest.raises(ValidationError) as caught:
        settings(discord_client_secret="autre-secret")
    assert "autre-secret" not in str(caught.value)
    assert "vont ensemble" in str(caught.value)


@pytest.mark.parametrize("url", ["http://bot.example", "https://bot.example/chemin", "bot.example"])
def test_unsafe_public_url_is_rejected(url: str) -> None:
    with pytest.raises(ValidationError):
        settings(public_url=url, discord_client_id="1", discord_client_secret="s")


def test_logs_redact_secrets_even_in_tracebacks() -> None:
    formatter = RedactingFormatter([TOKEN])
    try:
        raise RuntimeError(f"échec avec {TOKEN}")
    except RuntimeError as error:
        info = (type(error), error, error.__traceback__)
    record = logging.LogRecord("x", logging.ERROR, "f", 1, "token %s", (TOKEN,), info)
    assert TOKEN not in formatter.format(record)


@pytest.mark.parametrize(
    "text",
    ["discord.gg/abc", "https://DISCORD.com/invite/abc", "discordapp.com/invite/abc", r"discord\.gg/abc"],
)
def test_invites_detected(text: str) -> None:
    assert contains_invite(text)


@pytest.mark.parametrize("text", ["parlons de discord", "discord.com/channels/1/2", ""])
def test_normal_messages_not_flagged(text: str) -> None:
    assert not contains_invite(text)


def test_text_validation() -> None:
    assert parse_color("#FF0000") == 0xFF0000
    for bad in ("rouge", "#FFF", "-1", "#1234567"):
        with pytest.raises(UserError):
            parse_color(bad)
    assert parse_image_url("  ") is None
    assert parse_image_url("https://x.fr/a.png") == "https://x.fr/a.png"
    for url in ("http://x.fr/a", "javascript:alert(1)", "https://", "https://a@b.fr/", "https://[x"):
        with pytest.raises(UserError):
            parse_image_url(url)
    assert len(truncate("a" * 50, 10)) == 10
    assert normalize_command_name("!Mon Stream") == "mon_stream"
    for name in ("", "a" * 33, "<script>"):
        with pytest.raises(UserError):
            normalize_command_name(name)


def test_welcome_template_is_not_recursive() -> None:
    text = render_welcome("{user} sur {server} ({count}) {x}", user="@a", server="{user}", count=3)
    assert text == "@a sur {user} (3) {x}"


def test_poll_and_mentions() -> None:
    assert "Oui gagne avec 2" in poll_result(2, 1)
    assert "Non gagne avec 3" in poll_result(1, 3)
    assert "Égalité" in poll_result(0, 0)
    chunks = mention_chunks([10**18 + n for n in range(200)])
    assert len(chunks) == 3
    assert all(len(chunk) <= 2000 for chunk in chunks)


def test_links_file_is_valid() -> None:
    assert set(load_links().artists) == {"Inima", "Oddymatt", "RAWPVCK", "Dyph", "NRKI", "Light"}


def test_hierarchy() -> None:
    guild = f.make_guild()
    moderator, target = f.member(guild, f.MODERATOR), f.member(guild, f.MEMBER)
    permissions.ensure_can_moderate(moderator, target)
    permissions.ensure_can_moderate(f.member(guild, f.OWNER), f.member(guild, f.ADMIN))
    for actor, victim in ((f.MODERATOR, f.ADMIN), (f.ADMIN, f.OWNER), (f.ADMIN, f.ADMIN), (f.OWNER, f.BOT)):
        with pytest.raises(UserError):
            permissions.ensure_can_moderate(f.member(guild, actor), f.member(guild, victim))


def test_only_harmless_roles_can_be_offered() -> None:
    guild = f.make_guild()
    admin = f.member(guild, f.ADMIN)
    permissions.ensure_can_offer_role(admin, f.role(guild, f.ROLE_PLAIN))
    for role_id in (f.ROLE_SENSITIVE, f.ROLE_ADMIN, f.ROLE_HIGH, f.GUILD):
        with pytest.raises(UserError):
            permissions.ensure_can_offer_role(admin, f.role(guild, role_id))
    with pytest.raises(UserError):
        permissions.ensure_can_offer_role(f.member(guild, f.MEMBER), f.role(guild, f.ROLE_PLAIN))


def test_unexpected_errors_are_not_shown() -> None:
    assert user_message(RuntimeError("chemin /etc/secret")) is None
    assert user_message(UserError("ok")) == "ok"
    assert "permissions" in (user_message(f.http_error(discord.Forbidden, 403)) or "")
