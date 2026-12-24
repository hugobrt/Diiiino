"""Connexion avec Discord (OAuth2, code d'autorisation).

Seule l'identité est demandée (`identify`). Les droits sont ensuite lus dans l'état du bot,
à jour en continu, et non dans une liste fournie une seule fois à la connexion.
"""

from __future__ import annotations

from urllib.parse import urlencode

import aiohttp
from pydantic import BaseModel, ValidationError

from dino.core.errors import UserError

AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
API = "https://discord.com/api/v10"


class DiscordUser(BaseModel):
    id: int
    username: str


class _Token(BaseModel):
    access_token: str


class OAuthClient:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str, api: str = API) -> None:
        self._authorization = aiohttp.encode_basic_auth(client_id, client_secret)
        self._client_id = client_id
        self._redirect_uri = redirect_uri
        self._api = api

    def authorize_url(self, state: str) -> str:
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "response_type": "code",
                "scope": "identify",
                "state": state,
            }
        )
        return f"{AUTHORIZE_URL}?{query}"

    async def fetch_user(self, code: str) -> DiscordUser:
        """Échange le code contre l'identité ; le jeton d'accès n'est jamais conservé."""
        timeout = aiohttp.ClientTimeout(total=10)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as http:
                form = {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self._redirect_uri,
                }
                basic = {"Authorization": self._authorization}
                async with http.post(f"{self._api}/oauth2/token", data=form, headers=basic) as response:
                    response.raise_for_status()
                    token = _Token.model_validate(await response.json())
                headers = {"Authorization": f"Bearer {token.access_token}"}
                async with http.get(f"{self._api}/users/@me", headers=headers) as response:
                    response.raise_for_status()
                    return DiscordUser.model_validate(await response.json())
        except (aiohttp.ClientError, TimeoutError, ValidationError) as error:
            raise UserError("Connexion à Discord impossible. Réessaie.") from error
