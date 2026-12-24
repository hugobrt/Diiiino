from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import AsyncIterator
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import discord
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from dino.__main__ import run
from dino.core.bot import DinoBot
from dino.core.errors import UserError
from dino.services import guilds, web_sessions
from dino.web.app import RateLimiter, create_app
from dino.web.oauth import DiscordUser, OAuthClient
from tests import factories as f
from tests.test_core import settings

ORIGIN = "http://localhost:5000"
DASHBOARD = {"public_url": ORIGIN, "discord_client_id": "1", "discord_client_secret": "s"}


@dataclass
class Site:
    client: TestClient[web.Request, web.Application]
    bot: DinoBot
    guild: discord.Guild
    send: AsyncMock

    async def login(self, user_id: int) -> str:
        token = await web_sessions.create(self.bot.db, user_id, "<b>nom</b>")
        self.client.session.cookie_jar.update_cookies({"dino_session": token})
        session = await web_sessions.get(self.bot.db, token)
        assert session is not None
        return session.csrf_token

    async def post(self, path: str, origin: str | None = ORIGIN, **data: str) -> tuple[int, str]:
        headers = {"Origin": origin} if origin else {}
        async with self.client.post(path, data=data, headers=headers) as response:
            return response.status, await response.text()


@pytest.fixture
async def site(bot: DinoBot) -> AsyncIterator[Site]:
    guild = f.make_guild("<img src=x onerror=alert(1)>")
    bot.owner_id = f.OWNER
    bot._connection._guilds[guild.id] = guild
    with (
        patch.object(bot, "is_ready", return_value=True),
        patch.object(discord.TextChannel, "send", AsyncMock(return_value=MagicMock(id=555))) as send,
    ):
        async with TestClient(TestServer(create_app(bot, settings(**DASHBOARD)))) as client:
            yield Site(client, bot, guild, send)


GUILD_URL = f"/guild/{f.GUILD}"


async def test_anonymous_has_no_access(site: Site) -> None:
    page = await (await site.client.get("/")).text()
    assert "Se connecter" in page and "onerror" not in page
    response = await site.client.get(GUILD_URL, allow_redirects=False)
    assert response.status == 303
    _, text = await site.post(f"{GUILD_URL}/embed", channel=str(f.CHANNEL), title="t", description="d")
    assert "Se connecter" in text
    for old in ("/api/guilds", "/api/send-embed"):
        assert (await site.client.get(old)).status == 404
    site.send.assert_not_called()


async def test_member_without_permission_sees_nothing(site: Site) -> None:
    csrf = await site.login(f.MEMBER)
    assert "Aucun serveur" in await (await site.client.get("/")).text()
    assert (await site.client.get(GUILD_URL)).status == 404
    status, _ = await site.post(f"{GUILD_URL}/embed", csrf=csrf)
    assert status == 404
    status, _ = await site.post("/status", csrf=csrf, type="playing", text="x")
    assert status == 404


async def test_permission_loss_is_immediate(site: Site) -> None:
    await site.login(f.ADMIN)
    assert (await site.client.get(GUILD_URL)).status == 200
    f.member(site.guild, f.ADMIN)._roles = discord.utils.SnowflakeList([])
    assert (await site.client.get(GUILD_URL)).status == 404


async def test_csrf(site: Site) -> None:
    csrf = await site.login(f.ADMIN)
    data = {"channel": str(f.CHANNEL), "title": "t", "description": "d", "color": "#ffffff"}
    url = f"{GUILD_URL}/embed"
    assert (await site.post(url, **data))[0] == 403
    assert (await site.post(url, csrf="faux", **data))[0] == 403
    assert (await site.post(url, origin="https://evil.example", csrf=csrf, **data))[0] == 403
    assert (await site.post(url, origin=None, csrf=csrf, **data))[0] == 403
    site.send.assert_not_called()
    status, text = await site.post(url, csrf=csrf, **data)
    assert status == 200 and "Annonce envoyée" in text
    site.send.assert_awaited_once()


async def test_output_is_escaped_and_headers_set(site: Site) -> None:
    csrf = await site.login(f.ADMIN)
    await site.post(
        f"{GUILD_URL}/command",
        csrf=csrf,
        name="x",
        title="<script>1</script>",
        description="d",
        color="#ffffff",
    )
    response = await site.client.get(GUILD_URL)
    text = await response.text()
    assert "<script>" not in text and "&lt;script&gt;" in text
    assert "<img" not in text and "<b>nom" not in text
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert (await site.client.get("/static/style.css")).status == 200


async def test_sensitive_role_cannot_be_offered(site: Site) -> None:
    csrf = await site.login(f.ADMIN)
    page = await (await site.client.get(GUILD_URL)).text()
    assert f'value="{f.ROLE_PLAIN}"' in page and f'value="{f.ROLE_SENSITIVE}"' not in page
    for role_id in (f.ROLE_SENSITIVE, f.ROLE_ADMIN, f.ROLE_HIGH):
        for action, name in (("roles", "roles"), ("rules", "role")):
            _, text = await site.post(
                f"{GUILD_URL}/{action}", csrf=csrf, channel=str(f.CHANNEL), text="r", **{name: str(role_id)}
            )
            assert "❌" in text
    site.send.assert_not_called()
    _, text = await site.post(
        f"{GUILD_URL}/roles", csrf=csrf, channel=str(f.CHANNEL), roles=str(f.ROLE_PLAIN)
    )
    assert "Panneau de rôles envoyé" in text


async def test_welcome_and_event_flow(site: Site) -> None:
    csrf = await site.login(f.ADMIN)
    _, text = await site.post(
        f"{GUILD_URL}/welcome", csrf=csrf, channel=str(f.CHANNEL), message="Salut {user}", image=""
    )
    assert "Accueil enregistré" in text and "Salut {user}" in text
    _, text = await site.post(
        f"{GUILD_URL}/welcome", csrf=csrf, channel="", message="x", image="http://non-https.fr/a"
    )
    assert "Lien d&#39;image invalide" in text
    stored = await guilds.get_settings(site.bot.db, f.GUILD)
    assert stored is not None and stored.welcome_channel_id == f.CHANNEL
    _, text = await site.post(
        f"{GUILD_URL}/event", csrf=csrf, channel=str(f.CHANNEL), title="Tournoi", description="d", date="20h"
    )
    assert "Tournoi" in text and "0 participant" in text
    with patch.object(discord.TextChannel, "fetch_message", AsyncMock(return_value=MagicMock(embeds=[]))):
        _, text = await site.post(f"{GUILD_URL}/event-close", csrf=csrf, event="1")
        assert "Événement clôturé" in text
        _, text = await site.post(f"{GUILD_URL}/event-close", csrf=csrf, event="1")
        assert "déjà clôturé" in text


async def test_logout_revokes_the_session(site: Site) -> None:
    csrf = await site.login(f.ADMIN)
    await site.post("/logout", csrf=csrf)
    assert (await site.client.get(GUILD_URL, allow_redirects=False)).status == 303


async def test_oauth_state_and_login(site: Site) -> None:
    response = await site.client.get("/callback?code=x&state=forge")
    assert response.status == 400
    response = await site.client.get("/login", allow_redirects=False)
    assert response.headers["Location"].startswith("https://discord.com/oauth2/authorize?")
    state = response.cookies["dino_state"].value
    with patch.object(
        OAuthClient, "fetch_user", AsyncMock(return_value=DiscordUser(id=f.ADMIN, username="a"))
    ) as fetch:
        assert (await site.client.get("/callback?code=x&state=faux")).status == 400
        fetch.assert_not_called()
        response = await site.client.get(f"/callback?code=x&state={state}", allow_redirects=False)
    cookie = response.cookies["dino_session"]
    assert cookie["httponly"] and cookie["samesite"] == "Lax"
    assert (await site.client.get(GUILD_URL)).status == 200


async def test_oauth_exchange_against_fake_discord() -> None:
    async def token(request: web.Request) -> web.Response:
        assert request.headers["Authorization"].startswith("Basic ")
        good = (await request.post())["code"] == "bon"
        return web.json_response(
            {"access_token": "t"} if good else {"error": "x"}, status=200 if good else 400
        )

    async def me(request: web.Request) -> web.Response:
        assert request.headers["Authorization"] == "Bearer t"
        return web.json_response({"id": "42", "username": "u"})

    app = web.Application()
    app.router.add_post("/oauth2/token", token)
    app.router.add_get("/users/@me", me)
    async with TestServer(app) as server:
        client = OAuthClient("1", "s", "http://localhost/callback", api=str(server.make_url("")).rstrip("/"))
        assert (await client.fetch_user("bon")).id == 42
        with pytest.raises(UserError):
            await client.fetch_user("mauvais")


async def test_owner_status_and_not_ready(site: Site) -> None:
    csrf = await site.login(f.OWNER)
    with patch.object(site.bot, "change_presence", AsyncMock()) as presence:
        _, text = await site.post("/status", csrf=csrf, type="playing", text="Minecraft")
        assert "Statut mis à jour" in text
        _, text = await site.post("/status", csrf=csrf, type="__class__", text="x")
        assert "invalide" in text
    presence.assert_awaited_once()
    with patch.object(site.bot, "is_ready", return_value=False):
        assert (await site.client.get("/")).status == 503
        assert (await site.client.get("/healthz")).status == 200


def test_rate_limiter() -> None:
    limiter = RateLimiter(2, 60)
    assert [limiter.allow(1) for _ in range(3)] == [True, True, False]
    assert limiter.allow(2)


async def test_dashboard_disabled_serves_only_health(bot: DinoBot) -> None:
    async with TestClient(TestServer(create_app(bot, settings()))) as client:
        assert (await client.get("/healthz")).status == 200
        for path in ("/", "/login", "/static/style.css"):
            assert (await client.get(path)).status == 404


# --- Cycle de vie du processus ------------------------------------------------------------


async def wait_healthy(port: int) -> None:
    async with aiohttp.ClientSession() as http:
        for _ in range(100):
            try:
                async with http.get(f"http://127.0.0.1:{port}/healthz") as response:
                    if response.status == 200:
                        return
            except aiohttp.ClientError:
                await asyncio.sleep(0.05)
    raise AssertionError("serveur web injoignable")


async def test_sigterm_stops_cleanly(migrated_url: str, unused_tcp_port: int) -> None:
    connected, closed = asyncio.Event(), asyncio.Event()

    async def fake_start(self: DinoBot, token: str) -> None:
        connected.set()
        await closed.wait()

    async def fake_close(self: DinoBot) -> None:
        closed.set()

    with patch.object(DinoBot, "start", fake_start), patch.object(DinoBot, "close", fake_close):
        task = asyncio.create_task(run(settings(database_url=migrated_url, port=unused_tcp_port)))
        await wait_healthy(unused_tcp_port)
        await asyncio.wait_for(connected.wait(), 5)
        os.kill(os.getpid(), signal.SIGTERM)
        assert await asyncio.wait_for(task, 10) == 0


async def test_refused_token_exits_with_error(migrated_url: str, unused_tcp_port: int) -> None:
    with patch.object(DinoBot, "start", AsyncMock(side_effect=discord.LoginFailure("non"))):
        code = await asyncio.wait_for(run(settings(database_url=migrated_url, port=unused_tcp_port)), 10)
    assert code == 1
