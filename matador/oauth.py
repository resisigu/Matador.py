"""OAuth helpers for apps. Use an OIDC library for login and ID token validation."""
from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import urlencode

import aiohttp

from .http import DEFAULT_URL, origin, decode
from .errors import http_error


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class OAuthClient:
    def __init__(self, client_id: str, redirect_uri: str, *,
                 client_secret: str | None = None, base_url: str = DEFAULT_URL) -> None:
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self._client_secret = client_secret
        self.base_url = origin(base_url)

    def authorize_url(self, *, scopes: list[str], state: str, challenge: str | None = None) -> str:
        if not state:
            raise ValueError("Use a unique, unpredictable state and validate it on callback")
        if not challenge and not self._client_secret:
            raise ValueError("Public clients must use PKCE")
        params = {"client_id": self.client_id, "redirect_uri": self.redirect_uri,
                  "response_type": "code", "scope": " ".join(scopes), "state": state}
        if challenge:
            params.update(code_challenge=challenge, code_challenge_method="S256")
        return self.base_url + "/authorize?" + urlencode(params)

    async def _request(self, method: str, path: str, *, data: Any = None,
                       access_token: str | None = None) -> Any:
        headers = {"Accept": "application/json"}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), trust_env=False) as session:
            async with session.request(method, self.base_url + path, data=data, headers=headers,
                                       allow_redirects=False) as response:
                result = await decode(response)
                if 200 <= response.status < 300:
                    return result
                raise http_error(response.status, result)

    async def discovery(self) -> Any:
        return await self._request("GET", "/.well-known/openid-configuration")

    async def exchange_code(self, code: str, *, verifier: str | None = None) -> Any:
        if not verifier and not self._client_secret:
            raise ValueError("Public clients must use PKCE")
        params = {"grant_type": "authorization_code", "code": code,
                  "redirect_uri": self.redirect_uri, "client_id": self.client_id}
        if verifier:
            params["code_verifier"] = verifier
        if self._client_secret:
            params["client_secret"] = self._client_secret
        return await self._request("POST", "/api/v1/oauth/token", data=params)

    async def me(self, access_token: str) -> Any:
        return await self._request("GET", "/api/v1/oauth/me", access_token=access_token)

    async def servers(self, access_token: str) -> Any:
        return await self._request("GET", "/api/v1/oauth/servers", access_token=access_token)

    async def refresh(self, refresh_token: str) -> Any:
        params = {"grant_type": "refresh_token", "refresh_token": refresh_token,
                  "client_id": self.client_id}
        if self._client_secret:
            params["client_secret"] = self._client_secret
        return await self._request("POST", "/api/v1/oauth/token", data=params)
