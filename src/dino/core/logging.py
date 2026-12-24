"""Journalisation sur la sortie standard (collectée et conservée par l'hébergeur)."""

from __future__ import annotations

import logging
import sys


class RedactingFormatter(logging.Formatter):
    """Masque les secrets connus, y compris dans les traces d'exception."""

    def __init__(self, secrets: list[str]) -> None:
        super().__init__("%(asctime)s %(levelname)-8s %(name)s: %(message)s", "%Y-%m-%dT%H:%M:%S%z")
        self._secrets = [s for s in secrets if s]

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def setup_logging(level: str, secrets: list[str]) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingFormatter(secrets))
    logging.basicConfig(level=level, handlers=[handler], force=True)
    if level == "DEBUG":
        # Trop bavards, et susceptibles de journaliser des contenus de messages.
        for name in ("discord", "aiohttp", "asyncio"):
            logging.getLogger(name).setLevel(logging.INFO)
