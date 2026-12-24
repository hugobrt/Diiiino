"""Configuration, lue dans l'environnement et validée au démarrage."""

from __future__ import annotations

from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


def normalize_database_url(raw: str) -> str:
    """Convertit une URL PostgreSQL usuelle (Render) vers le pilote asyncpg."""
    url = make_url(raw)
    if url.get_backend_name() not in {"postgres", "postgresql"}:
        raise ValueError("DATABASE_URL doit désigner une base PostgreSQL")
    query = dict(url.query)
    # libpq dit « sslmode », asyncpg dit « ssl ».
    if "sslmode" in query:
        query["ssl"] = query.pop("sslmode")
    return url.set(drivername="postgresql+asyncpg", query=query).render_as_string(hide_password=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        env_ignore_empty=True,
        # Sans cela, une erreur de validation afficherait le token dans les logs.
        hide_input_in_errors=True,
    )

    discord_token: SecretStr
    database_url: SecretStr
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    port: int = Field(default=5000, ge=1, le=65535)
    # Le dashboard n'est servi que si ces trois valeurs sont fournies.
    public_url: str | None = None
    discord_client_id: str | None = None
    discord_client_secret: SecretStr | None = None

    @field_validator("discord_token")
    @classmethod
    def _token_not_placeholder(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value().count(".") != 2:
            raise ValueError("DISCORD_TOKEN n'a pas le format d'un token de bot")
        return value

    @field_validator("database_url")
    @classmethod
    def _database_url(cls, value: SecretStr) -> SecretStr:
        return SecretStr(normalize_database_url(value.get_secret_value()))

    @field_validator("public_url")
    @classmethod
    def _public_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        local = parts.hostname in {"localhost", "127.0.0.1"}
        if not parts.netloc or not (parts.scheme == "https" or (local and parts.scheme == "http")):
            raise ValueError("PUBLIC_URL doit être en https (http seulement pour localhost)")
        if parts.path not in {"", "/"} or parts.query or parts.fragment:
            raise ValueError("PUBLIC_URL ne doit contenir que l'origine, sans chemin")
        return f"{parts.scheme}://{parts.netloc}"

    @model_validator(mode="after")
    def _dashboard_all_or_nothing(self) -> Self:
        values = (self.public_url, self.discord_client_id, self.discord_client_secret)
        if any(values) and not all(values):
            raise ValueError(
                "Dashboard : PUBLIC_URL, DISCORD_CLIENT_ID et DISCORD_CLIENT_SECRET vont ensemble"
            )
        return self

    @property
    def dashboard_enabled(self) -> bool:
        return self.public_url is not None
