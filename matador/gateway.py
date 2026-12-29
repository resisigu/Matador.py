"""WebSocket connection using Matador's documented t/d event envelope."""
from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .errors import AuthenticationError, GatewayError
from .http import HTTPClient

log = logging.getLogger(__name__)


class Gateway:
    def __init__(self, http: HTTPClient, handler: Callable[[str, Any], Awaitable[None]], *,
                 shard_id: int = 0, shard_count: int = 1,
                 on_disconnect: Callable[[], None] | None = None) -> None:
        if shard_count < 1 or not 0 <= shard_id < shard_count:
            raise ValueError("Expected 0 <= shard_id < shard_count")
        self.http = http
        self.handler = handler
        self.shard_id = shard_id
        self.shard_count = shard_count
        self.on_disconnect = on_disconnect
        self._closed = asyncio.Event()
        self._ws: aiohttp.ClientWebSocketResponse | None = None

    async def close(self) -> None:
        self._closed.set()
        if self._ws is not None:
            await self._ws.close()

    async def run(self, *, reconnect: bool = True) -> None:
        delay = 1.0
        while not self._closed.is_set():
            ready = False
            connected_at = asyncio.get_running_loop().time()
            try:
                session = await self.http.session()
                params = {"shard": f"{self.shard_id},{self.shard_count}"} if self.shard_count > 1 else None
                async with session.ws_connect(self.http.base_url + "/api/v1/gateway",
                                              headers=self.http.auth_headers(), params=params,
                                              heartbeat=30) as ws:
                    self._ws = ws
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.ERROR:
                            raise GatewayError("WebSocket connection failed")
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        try:
                            event = json.loads(msg.data)
                        except (ValueError, TypeError):
                            log.warning("Ignoring invalid gateway JSON")
                            continue
                        if not isinstance(event, dict) or not isinstance(event.get("t"), str) or "d" not in event:
                            log.warning("Ignoring invalid gateway envelope")
                            continue
                        kind, data = event["t"], event["d"]
                        if not ready and kind != "READY":
                            log.warning("Ignoring event before READY")
                            continue
                        if kind == "READY":
                            ready = True
                        await self.handler(kind, data)
            except aiohttp.WSServerHandshakeError as exc:
                if exc.status in (401, 403):
                    raise AuthenticationError(exc.status, None, "Gateway authentication failed") from None
                if not reconnect:
                    raise GatewayError(f"Gateway handshake failed ({exc.status})") from None
                log.warning("Gateway handshake failed (%s); retrying", exc.status)
            except (aiohttp.ClientError, asyncio.TimeoutError, GatewayError) as exc:
                if not reconnect:
                    raise GatewayError("Gateway connection failed") from exc
                log.warning("Gateway disconnected (%s); retrying", type(exc).__name__)
            finally:
                self._ws = None
                if self.on_disconnect is not None:
                    self.on_disconnect()
            if not reconnect or self._closed.is_set():
                return
            if ready and asyncio.get_running_loop().time() - connected_at >= 30:
                delay = 1.0
            try:
                await asyncio.wait_for(self._closed.wait(), timeout=delay + random.uniform(0, delay / 4))
            except asyncio.TimeoutError:
                delay = min(delay * 2, 60.0)
