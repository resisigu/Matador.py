"""Incoming event verification and standalone posting webhooks."""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .http import decode, retry_delay, segment
from .errors import http_error
from .ui import present


def verify_signature(signing_key: str | bytes, header: str, body: bytes, *,
                     max_age: float = 300, now: float | None = None) -> bool:
    """Validate HMAC-SHA256 over timestamp + '.' + exact request body."""
    if max_age < 0 or not signing_key:
        return False
    try:
        pairs = [part.strip().split("=", 1) for part in header.split(",")]
        times = [v for k, v in pairs if k == "t"]
        signatures = [v for k, v in pairs if k == "v1"]
        if len(times) != 1 or not signatures:
            return False
        timestamp = times[0]
        if not timestamp.isascii() or not timestamp.isdecimal():
            return False
        if abs((time.time() if now is None else now) - int(timestamp)) > max_age:
            return False
        key = signing_key.encode() if isinstance(signing_key, str) else signing_key
        expected = hmac.new(key, timestamp.encode("ascii") + b"." + body, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, sig.lower()) for sig in signatures
                   if len(sig) == 64 and sig.isascii())
    except (ValueError, TypeError, OverflowError):
        return False


class Webhook:
    """Execute a channel webhook using its secret URL. No bot token is required."""
    def __init__(self, url: str, *, timeout: float = 30) -> None:
        parts = urlsplit(url)
        if not parts.hostname or parts.username or parts.password or parts.fragment:
            raise ValueError("Invalid webhook URL")
        if parts.scheme != "https" and not (
                parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")):
            raise ValueError("Webhook requires HTTPS")
        if parts.query:
            raise ValueError("Expected a webhook URL without query parameters")
        self._url = url.rstrip("/")
        self._timeout = timeout

    async def _request(self, method: str, suffix: str, payload: Any = None) -> Any:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self._timeout),
                                         trust_env=False) as session:
            async with session.request(method, self._url + suffix, json=payload,
                                       allow_redirects=False) as response:
                data = await decode(response)
                if 200 <= response.status < 300:
                    return data
                raise http_error(response.status, data,
                                 retry_delay(response.headers.get("Retry-After"))
                                 if response.status == 429 else None)

    @staticmethod
    def _payload(content: str | None, cards: Any, previews: bool | None,
                 name: str | None) -> dict[str, Any]:
        if cards is not None and len(cards) > 10:
            raise ValueError("Maximum 10 cards")
        return present({"content": content, "cards": cards, "previews": previews, "name": name})

    async def send(self, content: str | None = None, *, cards: Any = None,
                   previews: bool | None = None, name: str | None = None) -> Any:
        return await self._request("POST", "", self._payload(content, cards, previews, name))

    async def edit_message(self, message_id: Any, content: str | None = None, *,
                           cards: Any = None, previews: bool | None = None,
                           name: str | None = None) -> Any:
        return await self._request("PATCH", f"/messages/{segment(message_id)}",
                                   self._payload(content, cards, previews, name))

    async def delete_message(self, message_id: Any) -> Any:
        return await self._request("DELETE", f"/messages/{segment(message_id)}")
