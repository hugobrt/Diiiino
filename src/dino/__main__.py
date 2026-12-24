"""Point d'entrée : python -m dino"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

import discord
from aiohttp import web
from pydantic import ValidationError

from dino.config import Settings
from dino.core.bot import DinoBot
from dino.core.logging import setup_logging
from dino.database.engine import Database
from dino.web.app import create_app

log = logging.getLogger("dino")


async def _serve(bot: DinoBot, token: str) -> None:
    async with bot.db.single_instance():
        await bot.start(token)


async def run(settings: Settings) -> int:
    """Fait tourner bot et serveur web ensemble ; renvoie le code de sortie du processus."""
    db = Database(settings.database_url.get_secret_value())
    bot = DinoBot(db)
    # Journal d'accès désactivé : les URL de retour OAuth2 contiennent un code secret.
    runner = web.AppRunner(create_app(bot, settings), access_log=None)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(name, stop.set)

    try:
        await db.ping()
        await runner.setup()
        # Le conteneur doit accepter les connexions du routeur de l'hébergeur.
        await web.TCPSite(runner, "0.0.0.0", settings.port).start()  # noqa: S104
        log.info("Serveur web sur le port %d (dashboard : %s)", settings.port, settings.dashboard_enabled)

        bot_task = asyncio.create_task(_serve(bot, settings.discord_token.get_secret_value()))
        stop_task = asyncio.create_task(stop.wait())
        await asyncio.wait({bot_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
        stop_task.cancel()

        if stop.is_set():
            log.info("Arrêt demandé")
            await bot.close()
            if not bot.is_ready():
                bot_task.cancel()
            await asyncio.wait({bot_task}, timeout=15)
            return 0
        error = bot_task.exception()
        # Pas de boucle de reconnexion ici : discord.py gère les coupures réseau, et
        # l'hébergeur relance le processus avec un délai croissant.
        match error:
            case discord.LoginFailure():
                log.critical("DISCORD_TOKEN refusé par Discord")
            case discord.PrivilegedIntentsRequired():
                log.critical("Active « Server Members » et « Message Content » dans le portail développeur")
            case _:
                log.critical("Le bot s'est arrêté", exc_info=error)
        return 1
    finally:
        if not bot.is_closed():
            await bot.close()
        await runner.cleanup()
        await db.close()
        log.info("Arrêt terminé")


def main() -> None:
    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as error:
        sys.exit(f"Configuration invalide :\n{error}")
    secrets = [settings.discord_token.get_secret_value(), settings.database_url.get_secret_value()]
    if settings.discord_client_secret:
        secrets.append(settings.discord_client_secret.get_secret_value())
    setup_logging(settings.log_level, secrets)
    try:
        code = asyncio.run(run(settings))
    except Exception:
        log.critical("Démarrage impossible", exc_info=True)
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
