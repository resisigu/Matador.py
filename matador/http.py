"""Async REST transport. Paths are relative to the configured Matador origin."""
from __future__ import annotations

import asyncio
import json
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from .errors import http_error, InvalidData

DEFAULT_URL = "https://matador.chat"


def segment(value: Any) -> str:
    """Encode a single path segment; accept model objects as well as IDs."""
    value = getattr(value, "id", value)
    if value is None or isinstance(value, bool) or not str(value) or str(value) in (".", ".."):
        raise ValueError("Expected a valid ID or path segment")
    return quote(str(value), safe="")


def origin(url: str) -> str:
    url = url.rstrip("/")
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username or parts.password or parts.query or parts.fragment
            or parts.path):
        raise ValueError("base_url must be an HTTP(S) origin, without a path or credentials")
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("HTTPS is required except for local development")
    return url


def retry_delay(value: str | None) -> float:
    if value:
        try:
            seconds = float(value)
        except ValueError:
            try:
                seconds = (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
            except (ValueError, TypeError, OverflowError):
                seconds = 1.0
        if math.isfinite(seconds):
            return max(0.0, seconds)
    return 1.0


async def decode(response: aiohttp.ClientResponse) -> Any:
    raw = await response.read()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        return raw.decode("utf-8", errors="replace")


class HTTPClient:
    def __init__(self, *, base_url: str = DEFAULT_URL, timeout: float = 30,
                 max_rate_retries: int = 5, session: aiohttp.ClientSession | None = None) -> None:
        if timeout <= 0 or max_rate_retries < 0:
            raise ValueError("Invalid timeout or retry count")
        self.base_url = origin(base_url)
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.max_rate_retries = max_rate_retries
        self._session = session
        self._owns_session = session is None
        self._token: str | None = None

    @property
    def token(self) -> str | None:
        return self._token

    def set_token(self, token: str) -> None:
        if not isinstance(token, str) or not token.strip() or any(c.isspace() for c in token):
            raise ValueError("A nonempty bot token with no whitespace is required")
        self._token = token

    def auth_headers(self) -> dict[str, str]:
        if self._token is None:
            raise RuntimeError("Log in with a bot token first")
        return {"Authorization": f"Bot {self._token}"}

    async def session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=self.timeout, trust_env=False)
        elif self._session.closed:
            if not self._owns_session:
                raise RuntimeError("The supplied session is closed")
            self._session = aiohttp.ClientSession(timeout=self.timeout, trust_env=False)
        return self._session

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()

    async def request(self, method: str, path: str, *, auth: bool = True,
                      json: Any = None, data: Any = None,
                      params: dict[str, Any] | None = None,
                      headers: dict[str, str] | None = None,
                      rate_retries: int | None = None) -> Any:
        if not path.startswith("/") or path.startswith("//") or "\\" in path:
            raise ValueError("Expected an absolute path on the configured origin")
        if json is not None and data is not None:
            raise ValueError("Use either json or data")
        all_headers = {"User-Agent": "Matador.py", "Accept": "application/json"}
        all_headers.update(headers or {})
        if auth:
            all_headers.update(self.auth_headers())
        elif any(k.lower() == "authorization" for k in all_headers):
            raise ValueError("Unauthorized routes must not include bot authentication")
        session = await self.session()
        # A caller-supplied session must not inject default authorization/cookies into
        # unauthenticated interaction endpoints. Use a standalone session in that case.
        if not auth and session.headers.get("Authorization"):
            raise ValueError("The session must not provide default Authorization")
        retries = self.max_rate_retries if rate_retries is None else rate_retries
        if retries < 0:
            raise ValueError("rate_retries must be nonnegative")
        for attempt in range(retries + 1):
            async with session.request(method.upper(), self.base_url + path,
                                       json=json, data=data, params=params,
                                       headers=all_headers, timeout=self.timeout,
                                       allow_redirects=False) as response:
                result = await decode(response)
                if 200 <= response.status < 300:
                    return result
                delay = retry_delay(response.headers.get("Retry-After")) if response.status == 429 else None
                error = http_error(response.status, result, delay)
            if delay is None or attempt == retries:
                raise error
            # Retry only explicit rejection (429). Never replay ambiguous writes.
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")


    async def request_bytes(self, path: str, *, max_bytes: int = 25_000_000) -> bytes:
        """Bound memory use for binary endpoints; never follow credentials to redirects."""
        if not path.startswith("/api/v1/") or "\\" in path:
            raise ValueError("Expected a local API route")
        if type(max_bytes) is not int or not 1 <= max_bytes <= 25_000_000:
            raise ValueError("max_bytes must be 1 to 25000000")
        session = await self.session()
        async with session.get(self.base_url + path, headers=self.auth_headers(),
                               timeout=self.timeout, allow_redirects=False) as response:
            if not 200 <= response.status < 300:
                raise http_error(response.status, None)
            if response.content_length is not None and response.content_length > max_bytes:
                raise InvalidData("Download exceeds configured limit")
            result = bytearray()
            async for chunk in response.content.iter_chunked(65_536):
                if len(result) + len(chunk) > max_bytes:
                    raise InvalidData("Download exceeds configured limit")
                result.extend(chunk)
            return bytes(result)
