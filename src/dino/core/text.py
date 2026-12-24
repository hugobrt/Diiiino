"""Validation des textes fournis par les utilisateurs."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from dino.core.errors import UserError

BLURPLE = 0x5865F2


def truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def parse_color(value: str) -> int:
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", value.strip()):
        raise UserError("Couleur invalide : utilise un code comme #FF0000.")
    return int(value.strip().removeprefix("#"), 16)


def parse_image_url(value: str | None) -> str | None:
    """Le bot ne télécharge jamais cette URL : c'est Discord qui affiche l'image."""
    if not value or not value.strip():
        return None
    value = value.strip()
    try:
        parts = urlsplit(value)
        valid = parts.scheme == "https" and bool(parts.hostname) and parts.username is None
    except ValueError:
        valid = False
    if not valid or len(value) > 2000 or re.search(r"\s", value):
        raise UserError("Lien d'image invalide : une adresse https est attendue.")
    return value


def require_text(value: str, limit: int, label: str) -> str:
    value = value.strip()
    if not value:
        raise UserError(f"{label} : ce champ est obligatoire.")
    if len(value) > limit:
        raise UserError(f"{label} : {limit} caractères maximum.")
    return value
