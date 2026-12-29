"""WebSocket connection using Matador's documented t/d event envelope."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .errors import AuthenticationError, GatewayError
from .http import HTTPClient

log = logging.getLogger(__name__)


class Gateway:
    def __init__(self, http: HTTPClient, handler: Callable[[str, Any], Awaitable[None]], *,
                 shard_id: int = 0, shard_count: int = 1,
                 on_disconnect: Callable[[], None] | None = None,
                 diagnostic: Callable[[str], None] | None = None, ready_timeout: float = 30) -> None:
        if shard_count < 1 or not 0 <= shard_id < shard_count:
            raise ValueError("Expected 0 <= shard_id < shard_count")
        self.http = http
        self.handler = handler
        self.shard_id = shard_id
        self.shard_count = shard_count
        self.on_disconnect = on_disconnect
        self.diagnostic = diagnostic or (lambda message: None)
        self.ready_timeout = ready_timeout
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
                self.diagnostic(f"gateway connecting (shard={self.shard_id}/{self.shard_count})")
                async with session.ws_connect(self.http.base_url + "/api/v1/gateway",
                                              headers=self.http.auth_headers(), params=params,
                                              heartbeat=30, max_msg_size=8 * 1024 * 1024) as ws:
                    self._ws = ws
                    self.diagnostic("gateway connected; waiting for READY")
                    deadline = asyncio.get_running_loop().time() + self.ready_timeout
                    while not self._closed.is_set():
                        if ready:
                            msg = await ws.receive()
                        else:
                            remaining = deadline - asyncio.get_running_loop().time()
                            if remaining <= 0:
                                raise GatewayError("Gateway READY timed out")
                            msg = await asyncio.wait_for(ws.receive(), timeout=remaining)
                        if msg.type == aiohttp.WSMsgType.ERROR:
                            raise GatewayError("WebSocket connection failed")
                        if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                        aiohttp.WSMsgType.CLOSING):
                            break
                        if msg.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                            self.diagnostic(f"gateway control frame={msg.type.name}")
                            continue
                        self.diagnostic(f"gateway frame={msg.type.name} length={len(msg.data)}")
                        try:
                            event = json.loads(msg.data)
                        except (ValueError, TypeError, UnicodeError):
                            self.diagnostic("gateway invalid JSON")
                            log.warning("Ignoring invalid gateway JSON")
                            continue
                        if not isinstance(event, dict) or not isinstance(event.get("t"), str) or "d" not in event:
                            self.diagnostic("gateway invalid envelope (expected t/d)")
                            log.warning("Ignoring invalid gateway envelope")
                            continue
                        kind, data = event["t"], event["d"]
                        normalized = kind.upper().replace(".", "_").replace("-", "_")
                        if not ready and normalized != "READY":
                            label = normalized if re.fullmatch(r"[A-Z0-9_]{1,80}", normalized) else "<invalid>"
                            self.diagnostic(f"gateway ignored before READY: {label}")
                            log.warning("Ignoring event before READY")
                            continue
                        if normalized == "READY":
                            ready = True
                        await self.handler(kind, data)
                    self.diagnostic(f"gateway disconnected (close_code={ws.close_code}, ready={ready})")
                    if not ready and not self._closed.is_set():
                        raise GatewayError("Gateway closed before READY")
            except aiohttp.WSServerHandshakeError as exc:
                if exc.status in (401, 403):
                    raise AuthenticationError(exc.status, None, "Gateway authentication failed") from None
                if not reconnect:
                    raise GatewayError(f"Gateway handshake failed ({exc.status})") from None
                log.warning("Gateway handshake failed (%s); retrying", exc.status)
            except (aiohttp.ClientError, asyncio.TimeoutError, GatewayError) as exc:
                self.diagnostic(f"gateway connection failed ({type(exc).__name__})")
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
