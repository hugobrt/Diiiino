"""Serveur web : sonde de santé et dashboard d'administration.

Pages rendues côté serveur, sans JavaScript : la politique CSP interdit donc tout script.
"""

from __future__ import annotations

import hmac
import logging
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import NoReturn

import discord
from aiohttp import web
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from multidict import MultiMapping

from dino.config import Settings
from dino.core.bot import DinoBot
from dino.core.errors import UserError, user_message
from dino.core.permissions import ensure_can_offer_role
from dino.core.text import parse_color, parse_image_url, require_text
from dino.database.models import WebSession
from dino.services import activities, audit, guilds, publishing, web_sessions
from dino.web.oauth import OAuthClient

log = logging.getLogger(__name__)

type Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
type Form = MultiMapping[str | bytes | bytearray | web.FileField]

HERE = Path(__file__).parent
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    # « no-referrer » rendrait l'en-tête Origin nul et casserait le contrôle CSRF.
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}
ACTIVITY_TYPES = {
    "playing": discord.ActivityType.playing,
    "watching": discord.ActivityType.watching,
    "listening": discord.ActivityType.listening,
    "competing": discord.ActivityType.competing,
}


class RateLimiter:
    """Fenêtre glissante par utilisateur, en mémoire (une seule instance active)."""

    def __init__(self, limit: int, seconds: float) -> None:
        self._limit = limit
        self._seconds = seconds
        self._hits: dict[int, deque[float]] = {}

    def allow(self, key: int) -> bool:
        now = time.monotonic()
        for other in [k for k, hits in self._hits.items() if hits[-1] < now - self._seconds]:
            del self._hits[other]
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] < now - self._seconds:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        return True


def field(form: Form, name: str) -> str:
    value = form.get(name, "")
    # Les navigateurs envoient des fins de ligne CRLF.
    return value.replace("\r\n", "\n") if isinstance(value, str) else ""


def snowflake(value: str, label: str) -> int:
    value = value.strip()
    if not (value.isascii() and value.isdigit() and len(value) <= 20):
        raise UserError(f"{label} : identifiant invalide.")
    return int(value)


class Dashboard:
    def __init__(self, bot: DinoBot, settings: Settings) -> None:
        if not (settings.public_url and settings.discord_client_id and settings.discord_client_secret):
            raise ValueError("Dashboard non configuré")
        self.bot = bot
        self.origin = settings.public_url
        self.secure = self.origin.startswith("https://")
        # Le préfixe __Host- interdit à un sous-domaine voisin d'écraser le cookie.
        prefix = "__Host-" if self.secure else ""
        self.session_cookie = f"{prefix}dino_session"
        self.state_cookie = f"{prefix}dino_state"
        self.oauth = OAuthClient(
            settings.discord_client_id,
            settings.discord_client_secret.get_secret_value(),
            f"{self.origin}/callback",
        )
        self.limiter = RateLimiter(30, 60)
        self.templates = Environment(
            loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined
        )
        self.actions: dict[str, Callable[[discord.Member, Form], Awaitable[str]]] = {
            "welcome": self.save_welcome,
            "command": self.save_command,
            "command-delete": self.delete_command,
            "event": self.create_event,
            "event-close": self.close_event,
            "embed": self.send_embed,
            "rules": self.send_rules,
            "roles": self.send_roles,
        }

    def register(self, app: web.Application) -> None:
        app.middlewares.append(self.middleware)
        app.router.add_get("/", self.home)
        app.router.add_get("/login", self.login)
        app.router.add_get("/callback", self.callback)
        app.router.add_post("/logout", self.logout)
        app.router.add_post("/status", self.set_status)
        app.router.add_get(r"/guild/{guild_id:\d{1,20}}", self.guild_page)
        app.router.add_post(r"/guild/{guild_id:\d{1,20}}/{action}", self.guild_action)
        app.router.add_static("/static", HERE / "static")

    # --- Infrastructure -----------------------------------------------------------------

    @web.middleware
    async def middleware(self, request: web.Request, handler: Handler) -> web.StreamResponse:
        if request.path == "/healthz":
            return await handler(request)
        if not self.bot.is_ready():
            return self.page("message.html", status=503, message="Le bot démarre, réessaie dans un instant.")
        try:
            return await handler(request)
        except UserError as error:
            return self.page("message.html", status=400, message=str(error))
        except web.HTTPException:
            raise
        except Exception:
            log.exception("Erreur du dashboard sur %s %s", request.method, request.path)
            return self.page("message.html", status=500, message="Une erreur interne est survenue.")

    def page(self, template: str, *, status: int = 200, **context: object) -> web.Response:
        context.setdefault("session", None)
        body = self.templates.get_template(template).render(**context)
        return web.Response(text=body, status=status, content_type="text/html")

    async def session(self, request: web.Request) -> WebSession | None:
        token = request.cookies.get(self.session_cookie)
        return await web_sessions.get(self.bot.db, token) if token else None

    async def authorized_post(self, request: web.Request) -> tuple[WebSession, Form]:
        """Session valide, même origine, jeton CSRF et débit : exigés pour toute écriture."""
        session = await self.session(request)
        if session is None:
            raise web.HTTPSeeOther("/")
        if request.headers.get("Origin") != self.origin:
            raise web.HTTPForbidden(text="Origine refusée")
        form = await request.post()
        if not hmac.compare_digest(field(form, "csrf").encode(), session.csrf_token.encode()):
            raise web.HTTPForbidden(text="Jeton de formulaire invalide")
        if not self.limiter.allow(session.user_id):
            raise web.HTTPTooManyRequests(text="Trop de requêtes, patiente une minute.")
        return session, form

    async def member(self, session: WebSession, guild_id: int) -> discord.Member:
        """Membre autorisé à gérer ce serveur, vérifié à chaque requête.

        Même réponse que le serveur soit inconnu ou interdit : son existence n'est pas révélée.
        """
        guild = self.bot.get_guild(guild_id)
        member = guild.get_member(session.user_id) if guild else None
        if member is None or not member.guild_permissions.manage_guild:
            raise web.HTTPNotFound(text="Serveur introuvable")
        return member

    async def redirect(self, session: WebSession, location: str, flash: str) -> NoReturn:
        await web_sessions.set_flash(self.bot.db, session, flash)
        raise web.HTTPSeeOther(location)

    async def take_flash(self, session: WebSession) -> str | None:
        flash = session.flash
        if flash is not None:
            await web_sessions.set_flash(self.bot.db, session, None)
        return flash

    # --- Connexion ----------------------------------------------------------------------

    async def login(self, _: web.Request) -> web.StreamResponse:
        state = secrets.token_urlsafe(32)
        response = web.Response(status=303, headers={"Location": self.oauth.authorize_url(state)})
        response.set_cookie(
            self.state_cookie, state, max_age=600, httponly=True, secure=self.secure, samesite="Lax"
        )
        return response

    async def callback(self, request: web.Request) -> web.StreamResponse:
        expected = request.cookies.get(self.state_cookie, "")
        state = request.query.get("state", "")
        code = request.query.get("code", "")
        if not expected or not hmac.compare_digest(expected.encode(), state.encode()):
            raise UserError("Connexion expirée ou invalide : recommence.")
        if not code:
            raise UserError("Connexion annulée.")
        user = await self.oauth.fetch_user(code)
        token = await web_sessions.create(self.bot.db, user.id, user.username)
        log.info("Connexion au dashboard : utilisateur=%s", user.id)
        response = web.Response(status=303, headers={"Location": "/"})
        response.del_cookie(self.state_cookie, secure=self.secure, httponly=True, samesite="Lax")
        response.set_cookie(
            self.session_cookie,
            token,
            max_age=int(web_sessions.LIFETIME.total_seconds()),
            httponly=True,
            secure=self.secure,
            samesite="Lax",
        )
        return response

    async def logout(self, request: web.Request) -> web.StreamResponse:
        session, _ = await self.authorized_post(request)
        await web_sessions.revoke(self.bot.db, session)
        response = web.Response(status=303, headers={"Location": "/"})
        response.del_cookie(self.session_cookie, secure=self.secure, httponly=True, samesite="Lax")
        return response

    # --- Pages --------------------------------------------------------------------------

    async def home(self, request: web.Request) -> web.StreamResponse:
        session = await self.session(request)
        if session is None:
            return self.page("message.html", message="Connecte-toi pour gérer ton serveur.", login=True)
        manageable = [
            guild
            for guild in self.bot.guilds
            if (member := guild.get_member(session.user_id)) and member.guild_permissions.manage_guild
        ]
        return self.page(
            "home.html",
            session=session,
            flash=await self.take_flash(session),
            guilds=manageable,
            is_owner=await self.is_owner(session),
        )

    async def guild_page(self, request: web.Request) -> web.StreamResponse:
        session = await self.session(request)
        if session is None:
            raise web.HTTPSeeOther("/")
        member = await self.member(session, int(request.match_info["guild_id"]))
        guild = member.guild
        return self.page(
            "guild.html",
            session=session,
            flash=await self.take_flash(session),
            guild=guild,
            channels=[c for c in guild.text_channels if self.can_post(member, c)],
            roles=[r for r in reversed(guild.roles) if self.offerable(member, r)],
            welcome=await guilds.get_settings(self.bot.db, guild.id),
            commands=await guilds.list_commands(self.bot.db, guild.id),
            events=await activities.open_events(self.bot.db, guild.id),
            default_rules=publishing.DEFAULT_RULES,
        )

    async def guild_action(self, request: web.Request) -> web.StreamResponse:
        session, form = await self.authorized_post(request)
        member = await self.member(session, int(request.match_info["guild_id"]))
        name = request.match_info["action"]
        action = self.actions.get(name)
        if action is None:
            raise web.HTTPNotFound(text="Action inconnue")
        location = f"/guild/{member.guild.id}"
        try:
            message = await action(member, form)
        except (UserError, discord.HTTPException) as error:
            text = user_message(error)
            if text is None:
                log.warning("Action %s refusée par Discord : %s", name, error)
                text = "Discord a refusé la demande."
            await self.redirect(session, location, f"❌ {text}")
        await audit.record(self.bot.db, member.guild.id, member.id, f"dashboard.{name}", message)
        await self.redirect(session, location, f"✅ {message}")

    # --- Actions ------------------------------------------------------------------------

    @staticmethod
    def can_post(member: discord.Member, channel: discord.TextChannel) -> bool:
        """Le dashboard ne donne accès à aucun salon où le membre ne pourrait pas écrire."""
        mine = channel.permissions_for(member)
        bot = channel.permissions_for(member.guild.me)
        return mine.view_channel and mine.send_messages and bot.view_channel and bot.send_messages

    @staticmethod
    def offerable(member: discord.Member, role: discord.Role) -> bool:
        try:
            ensure_can_offer_role(member, role)
        except UserError:
            return False
        return True

    def channel(self, member: discord.Member, form: Form) -> discord.TextChannel:
        channel = member.guild.get_channel(snowflake(field(form, "channel"), "Salon"))
        if not isinstance(channel, discord.TextChannel) or not self.can_post(member, channel):
            raise UserError("Salon introuvable ou inaccessible.")
        return channel

    @staticmethod
    def role(member: discord.Member, value: str) -> discord.Role:
        role = member.guild.get_role(snowflake(value, "Rôle"))
        if role is None:
            raise UserError("Rôle introuvable.")
        return role

    async def save_welcome(self, member: discord.Member, form: Form) -> str:
        channel_id = self.channel(member, form).id if field(form, "channel") else None
        await guilds.save_welcome(
            self.bot.db, member.guild.id, channel_id, field(form, "message"), field(form, "image")
        )
        return "Accueil enregistré." if channel_id else "Accueil désactivé."

    async def save_command(self, member: discord.Member, form: Form) -> str:
        name = await guilds.save_command(
            self.bot.db,
            member.guild.id,
            field(form, "name"),
            field(form, "title"),
            field(form, "description"),
            field(form, "color"),
        )
        return f"Commande !{name} enregistrée."

    async def delete_command(self, member: discord.Member, form: Form) -> str:
        name = field(form, "name")
        if not await guilds.delete_command(self.bot.db, member.guild.id, name):
            raise UserError("Commande introuvable.")
        return f"Commande !{name} supprimée."

    async def create_event(self, member: discord.Member, form: Form) -> str:
        await publishing.publish_event(
            self.bot,
            member,
            self.channel(member, form),
            title=require_text(field(form, "title"), 200, "Titre"),
            description=require_text(field(form, "description"), 3500, "Description"),
            date=require_text(field(form, "date"), 200, "Date"),
        )
        return "Événement créé."

    async def close_event(self, member: discord.Member, form: Form) -> str:
        await publishing.close_event(self.bot, member.guild, snowflake(field(form, "event"), "Événement"))
        return "Événement clôturé."

    async def send_embed(self, member: discord.Member, form: Form) -> str:
        channel = self.channel(member, form)
        embed = discord.Embed(
            title=require_text(field(form, "title"), 256, "Titre"),
            description=require_text(field(form, "description"), 4000, "Description"),
            color=parse_color(field(form, "color")),
        )
        embed.set_image(url=parse_image_url(field(form, "image")))
        await channel.send(embed=embed)
        return f"Annonce envoyée dans #{channel.name}."

    async def send_rules(self, member: discord.Member, form: Form) -> str:
        message_id = field(form, "message_id")
        await publishing.publish_rules(
            self.bot,
            member,
            self.channel(member, form),
            self.role(member, field(form, "role")),
            text=require_text(field(form, "text"), 4000, "Texte"),
            message_id=snowflake(message_id, "Message") if message_id.strip() else None,
        )
        return "Règlement modifié." if message_id.strip() else "Règlement envoyé."

    async def send_roles(self, member: discord.Member, form: Form) -> str:
        roles = [self.role(member, value) for value in form.getall("roles", []) if isinstance(value, str)]
        await publishing.publish_role_panel(self.bot, member, self.channel(member, form), roles)
        return "Panneau de rôles envoyé."

    async def is_owner(self, session: WebSession) -> bool:
        return await self.bot.is_owner(discord.Object(session.user_id))  # type: ignore[arg-type]

    async def set_status(self, request: web.Request) -> web.StreamResponse:
        session, form = await self.authorized_post(request)
        if not await self.is_owner(session):
            raise web.HTTPNotFound(text="Page introuvable")
        try:
            activity_type = ACTIVITY_TYPES.get(field(form, "type"))
            if activity_type is None:
                raise UserError("Type d'activité invalide.")
            name = require_text(field(form, "text"), 128, "Texte")
        except UserError as error:
            await self.redirect(session, "/", f"❌ {error}")
        await self.bot.change_presence(activity=discord.Activity(type=activity_type, name=name))
        await self.redirect(session, "/", "✅ Statut mis à jour.")


async def _security_headers(_: web.Request, response: web.StreamResponse) -> None:
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)


def create_app(bot: DinoBot, settings: Settings) -> web.Application:
    app = web.Application(client_max_size=64 * 1024)
    app.on_response_prepare.append(_security_headers)

    async def healthz(_: web.Request) -> web.Response:
        # Répond aussi pendant l'attente du verrou d'instance, sinon Render n'arrêterait
        # jamais l'ancienne version. Un bot arrêté termine le processus entier.
        closed = bot.is_closed()
        return web.Response(text="arrêt" if closed else "ok", status=503 if closed else 200)

    app.router.add_get("/healthz", healthz)
    if settings.dashboard_enabled:
        Dashboard(bot, settings).register(app)
    return app
