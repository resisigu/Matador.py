"""High-level asynchronous client and documented bot REST operations."""
from __future__ import annotations

import asyncio
import inspect
import logging
import mimetypes
import os
import re
from collections import defaultdict
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any

import aiohttp

from .errors import InvalidData
from .gateway import Gateway
from .http import DEFAULT_URL, HTTPClient, segment
from .models import Channel, ChannelKind, Interaction, Member, Message, Role, Server, User
from .permissions import PermissionOverwrite, permission_mask
from .ui import message_payload, serialize
from .utils import snowflake

log = logging.getLogger(__name__)


def _event_name(name: str) -> str:
    name = name.lower().removeprefix("on_")
    return name


def _wire_event_name(kind: str) -> str:
    return kind.upper().replace(".", "_").replace("-", "_")


def _objects(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        value = list(value.values())
    return [v for v in value if isinstance(v, dict) and "id" in v] if isinstance(value, list) else []


class Client:
    """Register async event handlers with @client.event or @client.listen()."""

    def __init__(self, *, base_url: str | None = None, app_id: Any = None,
                 shard_id: int = 0, shard_count: int = 1,
                 session: aiohttp.ClientSession | None = None,
                 timeout: float = 30, max_rate_retries: int = 5,
                 debug: bool | None = None) -> None:
        self.http = HTTPClient(base_url=base_url or os.getenv("MATADOR_URL") or DEFAULT_URL,
                               session=session, timeout=timeout, max_rate_retries=max_rate_retries)
        value = app_id if app_id is not None else os.getenv("MATADOR_APP_ID")
        self.app_id = snowflake(value) if value else None
        self.shard_id, self.shard_count = shard_id, shard_count
        if shard_count < 1 or not 0 <= shard_id < shard_count:
            raise ValueError("Expected 0 <= shard_id < shard_count")
        self.debug = (os.getenv("MATADOR_DEBUG", "").lower() in ("1", "true", "yes")
                      if debug is None else bool(debug))
        self.gateway_event_counts: dict[str, int] = defaultdict(int)
        self._gateway: Gateway | None = None
        self._ready = asyncio.Event()
        self._closed = False
        self._running = False
        self._events: dict[str, Callable[..., Coroutine[Any, Any, Any]]] = {}
        self._listeners: dict[str, list[Callable[..., Any]]] = defaultdict(list)
        self._waiters: dict[str, list[tuple[asyncio.Future, Callable[..., bool]]]] = defaultdict(list)
        self._tasks: set[asyncio.Task] = set()
        self.user: User | None = None
        self.profile: Any = None
        self.ready_data: Any = None
        self._channels: dict[str, Channel] = {}
        self._servers: dict[str, Server] = {}

    @classmethod
    def from_env(cls, **kwargs: Any) -> Client:
        return cls(**kwargs)

    @property
    def channels(self) -> list[Channel]:
        return list(self._channels.values())

    @property
    def servers(self) -> list[Server]:
        return list(self._servers.values())

    def get_channel(self, channel_id: Any) -> Channel | None:
        return self._channels.get(snowflake(channel_id))

    def get_server(self, server_id: Any) -> Server | None:
        return self._servers.get(snowflake(server_id))

    def is_ready(self) -> bool:
        return self._ready.is_set()

    def is_closed(self) -> bool:
        return self._closed

    async def wait_until_ready(self) -> None:
        await self._ready.wait()

    def event(self, func: Callable[..., Coroutine[Any, Any, Any]]) -> Callable[..., Any]:
        if not inspect.iscoroutinefunction(func):
            raise TypeError("Events must be async functions")
        self._events[_event_name(func.__name__)] = func
        return func

    def add_listener(self, func: Callable[..., Any], name: str | None = None) -> None:
        if not inspect.iscoroutinefunction(func):
            raise TypeError("Listeners must be async functions")
        self._listeners[_event_name(name or func.__name__)].append(func)

    def remove_listener(self, func: Callable[..., Any], name: str | None = None) -> None:
        listeners = self._listeners[_event_name(name or func.__name__)]
        if func in listeners:
            listeners.remove(func)

    def listen(self, name: str | None = None) -> Callable[..., Any]:
        def register(func: Callable[..., Any]) -> Callable[..., Any]:
            self.add_listener(func, name)
            return func
        return register

    async def wait_for(self, event: str, *, check: Callable[..., bool] | None = None,
                       timeout: float | None = None) -> Any:
        key = _event_name(event)
        future = asyncio.get_running_loop().create_future()
        pair = (future, check or (lambda *args: True))
        self._waiters[key].append(pair)
        try:
            return await asyncio.wait_for(future, timeout)
        finally:
            if pair in self._waiters[key]:
                self._waiters[key].remove(pair)

    def _schedule(self, func: Callable[..., Any], name: str, args: tuple[Any, ...]) -> None:
        async def runner() -> None:
            try:
                await func(*args)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                try:
                    await self.on_error(name, exc)
                except Exception:
                    log.error("Error handler failed")
        task = asyncio.create_task(runner(), name=f"matador:{name}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def on_error(self, event: str, error: Exception) -> None:
        handler = self._events.get("error")
        if handler is not None:
            await handler(event, error)
        else:
            # Do not log exception messages or tracebacks that may contain interaction tokens.
            log.error("Unhandled error in %s: %s", event, type(error).__name__)

    def dispatch(self, event: str, *args: Any) -> None:
        key = _event_name(event)
        for future, check in list(self._waiters.get(key, [])):
            if future.done():
                continue
            try:
                result = check(*args)
                if inspect.isawaitable(result):
                    if inspect.iscoroutine(result):
                        result.close()
                    raise TypeError("wait_for check must be synchronous")
                if result:
                    future.set_result(args[0] if len(args) == 1 else args)
            except Exception as exc:
                future.set_exception(exc)
        handler = self._events.get(key) or getattr(self, f"on_{key}", None)
        if handler is not None:
            self._schedule(handler, key, args)
        for listener in self._listeners.get(key, [])[:]:
            self._schedule(listener, key, args)

    def _debug(self, message: str) -> None:
        if self.debug:
            print(f"[Matador.py] {message}", flush=True)

    def _read_identity(self, data: Any, *, profile: bool = False) -> None:
        if not isinstance(data, dict):
            return
        app = data.get("app") or data.get("application")
        candidate = data.get("app_id") or (app.get("id") if isinstance(app, dict) else None)
        # GET /bot identifies the application; READY.me identifies the bot user.
        if candidate is None and profile:
            candidate = data.get("id")
        if self.app_id is None and candidate is not None:
            try:
                self.app_id = snowflake(candidate)
            except (TypeError, ValueError):
                pass
        user = data.get("me") or data.get("user") or data.get("bot")
        # Older fixtures and API variants with explicit app_id may expose a
        # flattened user. Never mistake the application ID alone for a user.
        if (not isinstance(user, dict) and profile and "app_id" in data
                and "id" in data and ("name" in data or "username" in data)):
            user = data
        if isinstance(user, dict) and "id" in user:
            try:
                model = User(self, user)
                _ = model.id
                self.user = model
            except (TypeError, ValueError):
                pass

    async def _handle_gateway(self, kind: str, data: Any) -> None:
        self.dispatch("raw_event", kind, data)
        kind = _wire_event_name(kind)
        if re.fullmatch(r"[A-Z0-9_]{1,80}", kind):
            self.gateway_event_counts[kind] += 1
            self._debug(f"gateway event={kind} count={self.gateway_event_counts[kind]}")
        if kind == "READY":
            self.ready_data = data
            self._read_identity(data)
            self._channels.clear()
            self._servers.clear()
            if isinstance(data, dict):
                for info in _objects(data.get("servers")):
                    try:
                        server = Server(self, info)
                        self._servers[server.id] = server
                        for ch in _objects(info.get("channels")):
                            channel = Channel(self, {"server_id": server.id, **ch})
                            self._channels[channel.id] = channel
                    except (ValueError, TypeError):
                        continue
                for info in _objects(data.get("channels")):
                    try:
                        channel = Channel(self, info)
                        self._channels[channel.id] = channel
                    except (ValueError, TypeError):
                        continue
                for info in _objects(data.get("dms")):
                    try:
                        channel = Channel(self, info)
                        self._channels[channel.id] = channel
                    except (ValueError, TypeError):
                        continue
            self._debug(f"ready: app_id={self.app_id}, bot_user={self.user.id if self.user else None}, "
                        f"servers={len(self._servers)}, channels={len(self._channels)}")
            self._ready.set()
            self.dispatch("ready")
            return
        if kind in ("MESSAGE_CREATE", "MESSAGE_UPDATE"):
            if not isinstance(data, dict):
                self._debug("message ignored: payload is not an object")
                return
            # The documented payload is flat. Accept a named message wrapper
            # as well, without treating unrelated events as message creation.
            nested = data.get("message")
            if isinstance(nested, dict):
                data = {**data, **nested}
            message = Message(self, data)
            try:
                _ = message.id, message.channel_id
            except (KeyError, TypeError, ValueError):
                self._debug("message ignored: missing or invalid message/channel ID")
                return
            self._debug(f"message: id={message.id}, content_length={len(message.content)}, "
                        f"content_present={message.has_content}, author_present={message.author is not None}")
            self.dispatch(kind.lower(), message)
            if kind == "MESSAGE_CREATE":
                self.dispatch("message", message)
            return
        if kind == "INTERACTION" and isinstance(data, dict):
            interaction = Interaction(self, data)
            try:
                _ = interaction.id
                if not isinstance(data.get("token"), str) or not data["token"]:
                    raise ValueError("Missing interaction token")
            except (KeyError, TypeError, ValueError):
                self._debug("interaction ignored: missing or invalid ID/token")
                return
            self.dispatch("interaction", interaction)
            return
        # Future and undocumented event names remain available with their original payload.
        self.dispatch(kind.lower(), data)

    async def login(self, token: str | None = None) -> Any:
        token = token or os.getenv("MATADOR_TOKEN")
        if not token:
            raise ValueError("Pass a bot token or set MATADOR_TOKEN")
        self.http.set_token(token)
        self.profile = await self.http.request("GET", "/api/v1/bot")
        self._read_identity(self.profile, profile=True)
        self._debug(f"login succeeded; app_id={self.app_id}")
        return self.profile

    async def setup_hook(self) -> None:
        """Override to perform async setup after login, before the gateway connects."""

    async def connect(self, *, reconnect: bool = True) -> None:
        if self._gateway is not None:
            raise RuntimeError("Client is already connected")
        self.http.auth_headers()
        self._gateway = Gateway(self.http, self._handle_gateway, shard_id=self.shard_id,
                                shard_count=self.shard_count, on_disconnect=self._ready.clear,
                                diagnostic=self._debug)
        try:
            await self._gateway.run(reconnect=reconnect)
        finally:
            self._gateway = None
            self._ready.clear()

    async def start(self, token: str | None = None, *, reconnect: bool = True) -> None:
        if self._running or self._closed:
            raise RuntimeError("Use a new Client or run only once")
        self._running = True
        try:
            await self.login(token)
            await self.setup_hook()
            if not self._closed:
                await self.connect(reconnect=reconnect)
        finally:
            await self.close()
            self._running = False

    def run(self, token: str | None = None, *, reconnect: bool = True) -> None:
        """Blocking entry point. Use await start() from an existing event loop."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("Use await client.start() inside an event loop")
        try:
            asyncio.run(self.start(token, reconnect=reconnect))
        except KeyboardInterrupt:
            pass

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._ready.clear()
        if self._gateway is not None:
            await self._gateway.close()
        for waiters in self._waiters.values():
            for future, _ in waiters:
                if not future.done():
                    future.cancel()
        tasks = [t for t in self._tasks if t is not asyncio.current_task()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self.http.close()

    async def __aenter__(self) -> Client:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Use the low-level REST API for additional documented endpoints."""
        return await self.http.request(method, path, **kwargs)

    def _model(self, cls: type, data: Any, defaults: dict[str, Any] | None = None) -> Any:
        if not isinstance(data, Mapping):
            raise InvalidData(f"Expected a JSON object for {cls.__name__}; use request() for raw responses")
        return cls(self, {**(defaults or {}), **data})

    async def send_message(self, channel: Any, content: str | None = None, **kwargs: Any) -> Message | None:
        channel_id = snowflake(channel)
        data = await self.request("POST", f"/api/v1/channels/{channel_id}/messages",
                                  json=message_payload(content, **kwargs))
        # A successful write may have no response body (e.g. HTTP 204).
        if data is None:
            return None
        return self._message_receipt(data, channel_id)

    async def fetch_message(self, channel: Any, message: Any) -> Message:
        channel_id, message_id = snowflake(channel), snowflake(message)
        data = await self.request("GET", f"/api/v1/channels/{channel_id}/messages/{message_id}")
        return self._message_receipt(data, channel_id, message_id)

    def _message_receipt(self, data: Any, channel_id: str, message_id: str | None = None) -> Message:
        if isinstance(data, Mapping) and isinstance(data.get("message"), Mapping):
            data = data["message"]
        defaults = {"channel_id": channel_id}
        if message_id is not None:
            defaults["id"] = message_id
        message = self._model(Message, data, defaults)
        try:
            if message.channel_id != channel_id or (message_id is not None and message.id != message_id):
                raise InvalidData("Message receipt IDs do not match request")
            _ = message.id
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidData("Invalid message receipt") from exc
        return message

    async def edit_message(self, channel: Any, message: Any, content: str | None = None, **kwargs: Any) -> Message | None:
        channel_id, message_id = snowflake(channel), snowflake(message)
        data = await self.request("PATCH", f"/api/v1/channels/{channel_id}/messages/{message_id}",
                                  json=message_payload(content, **kwargs))
        if data is None:
            return None
        return self._message_receipt(data, channel_id, message_id)

    async def upload_file(self, channel: Any, path: str | Path, *, name: str | None = None,
                          content_type: str | None = None) -> Any:
        """Experimental raw-body upload; docs do not specify the encoding or response schema."""
        path = Path(path)
        data = await asyncio.to_thread(path.read_bytes)
        return await self.request("POST", f"/api/v1/channels/{snowflake(channel)}/files",
                                  params={"name": name or path.name}, data=data,
                                  headers={"Content-Type": content_type or mimetypes.guess_type(path.name)[0]
                                           or "application/octet-stream"})

    async def create_channel(self, server: Any, name: str, *, kind: str = "text",
                             topic: str | None = None, parent_id: Any = None,
                             overwrites: list[Any] | None = None) -> Channel:
        server_id = snowflake(server)
        payload = {"name": name, "kind": kind}
        if topic is not None:
            payload["topic"] = topic
        if parent_id is not None:
            payload["parent_id"] = snowflake(parent_id)
        if overwrites is not None:
            payload["overwrites"] = serialize(overwrites)
        data = await self.request("POST", f"/api/v1/servers/{server_id}/channels", json=payload)
        channel = self._created_resource(Channel, data, {"server_id": server_id, **payload})
        self._channels[channel.id] = channel
        return channel

    def _created_resource(self, cls: type, data: Any, defaults: dict[str, Any]) -> Any:
        # Community implementations accept either a bare ID or an object.
        if isinstance(data, (str, int)) and not isinstance(data, bool):
            data = {"id": data}
        result = self._model(cls, data, defaults)
        try:
            _ = result.id
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidData("Missing or invalid created resource ID") from exc
        if "server_id" in defaults and result.server_id != defaults["server_id"]:
            raise InvalidData("Created resource has an unexpected server ID")
        return result

    # Experimental Bot API helpers. Routes and wire values are based on
    # Torero 1.3.0's community contracts; verify against a live test bot.
    async def create_category(self, server: Any, name: str, *,
                              overwrites: list[Any] | None = None) -> Channel:
        return await self.create_channel(server, name, kind=ChannelKind.category.value,
                                         overwrites=overwrites)

    async def rename_channel(self, channel: Any, name: str) -> None:
        channel_id = snowflake(channel)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Expected a nonempty channel name")
        await self.request("PATCH", f"/api/v1/channels/{channel_id}", json={"name": name})
        cached = self.get_channel(channel_id)
        if cached is not None:
            cached.raw["name"] = name
        if isinstance(channel, Channel):
            channel.raw["name"] = name

    async def set_channel_topic(self, channel: Any, topic: str) -> None:
        channel_id = snowflake(channel)
        await self.request("PATCH", f"/api/v1/channels/{channel_id}", json={"topic": topic})
        cached = self.get_channel(channel_id)
        if cached is not None:
            cached.raw["topic"] = topic

    async def delete_channel(self, channel: Any) -> None:
        channel_id = snowflake(channel)
        await self.request("DELETE", f"/api/v1/channels/{channel_id}")
        self._channels.pop(channel_id, None)

    async def set_channel_overwrite(self, channel: Any, overwrite: PermissionOverwrite) -> None:
        data = overwrite.to_dict()
        await self.request("PUT", f"/api/v1/channels/{snowflake(channel)}/overwrites/{data['target']}",
                           json=data)

    async def delete_channel_overwrite(self, channel: Any, target: Any) -> None:
        await self.request("DELETE", f"/api/v1/channels/{snowflake(channel)}/overwrites/{snowflake(target)}")

    def _message_list(self, data: Any, channel_id: str) -> list[Message]:
        if not isinstance(data, list):
            raise InvalidData("Expected a list of messages")
        return [self._message_receipt(item, channel_id) for item in data]

    async def fetch_messages(self, channel: Any, *, before: Any = None,
                             after: Any = None, around: Any = None) -> list[Message]:
        """Fetch one history page; optionally choose exactly one cursor."""
        channel_id = snowflake(channel)
        params = {k: snowflake(v) for k, v in
                  (("before", before), ("after", after), ("around", around)) if v is not None}
        if len(params) > 1:
            raise ValueError("Use at most one pagination cursor")
        data = await self.request("GET", f"/api/v1/channels/{channel_id}/messages", params=params)
        return self._message_list(data, channel_id)

    async def fetch_pins(self, channel: Any) -> list[Message]:
        channel_id = snowflake(channel)
        return self._message_list(await self.request("GET", f"/api/v1/channels/{channel_id}/pins"),
                                  channel_id)

    async def delete_message(self, channel: Any, message: Any) -> None:
        await self.request("DELETE", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}")

    async def set_message_pin(self, channel: Any, message: Any, *, pinned: bool = True) -> None:
        await self.request("PUT" if pinned else "DELETE",
                           f"/api/v1/channels/{snowflake(channel)}/pins/{snowflake(message)}")

    async def set_reaction(self, channel: Any, message: Any, emoji: str, *, added: bool = True) -> None:
        if not isinstance(emoji, str) or not emoji or emoji in (".", "..") or any(
                c.isspace() or not c.isprintable() for c in emoji if c not in ("\u200d", "\ufe0f")):
            raise ValueError("Expected an emoji or reaction identifier")
        await self.request("PUT" if added else "DELETE",
                           f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/reactions/{segment(emoji)}")

    async def trigger_typing(self, channel: Any) -> None:
        await self.request("POST", f"/api/v1/channels/{snowflake(channel)}/typing")

    async def create_role(self, server: Any, name: str, *, permissions: int | str = 0) -> Role:
        server_id = snowflake(server)
        mask = permission_mask(permissions)
        data = await self.request("POST", f"/api/v1/servers/{server_id}/roles",
                                  json={"name": name, "permissions": mask})
        return self._created_resource(Role, data, {"server_id": server_id, "name": name, "permissions": mask})

    async def edit_role(self, server: Any, role: Any, *, name: str | None = None,
                        permissions: int | str | None = None, hoist: bool | None = None,
                        mentionable: bool | None = None) -> None:
        """Experimental partial update. A supplied mask replaces all permission bits."""
        server_id, role_id = snowflake(server), snowflake(role)
        if isinstance(role, Role) and role.server_id not in (None, server_id):
            raise ValueError("Role belongs to another server")
        payload: dict[str, Any] = {}
        if name is not None:
            if not isinstance(name, str) or not name.strip() or any(ord(c) < 32 or ord(c) == 127 for c in name):
                raise ValueError("Expected a nonempty role name without control characters")
            payload["name"] = name
        if permissions is not None:
            payload["permissions"] = permission_mask(permissions)
        for key, value in (("hoist", hoist), ("mentionable", mentionable)):
            if value is not None:
                if type(value) is not bool:
                    raise TypeError(f"{key} must be a bool")
                payload[key] = value
        if not payload:
            raise ValueError("Supply at least one role field to edit")
        await self.request("PATCH", f"/api/v1/servers/{server_id}/roles/{role_id}", json=payload)
        if isinstance(role, Role):
            role.raw.update(payload)

    async def rename_role(self, server: Any, role: Any, name: str) -> None:
        await self.edit_role(server, role, name=name)

    async def reorder_roles(self, server: Any, roles: list[Any]) -> None:
        """Submit the entire role order as provided, without assuming rank direction."""
        server_id = snowflake(server)
        if any(isinstance(role, Role) and role.server_id not in (None, server_id) for role in roles):
            raise ValueError("Role belongs to another server")
        ids = [snowflake(role) for role in roles]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("Supply a nonempty order of distinct role IDs")
        await self.request("PUT", f"/api/v1/servers/{server_id}/roles", json=ids)

    async def delete_role(self, server: Any, role: Any) -> None:
        await self.request("DELETE", f"/api/v1/servers/{snowflake(server)}/roles/{snowflake(role)}")

    async def set_member_role(self, server: Any, person: Any, role: Any, *, added: bool = True) -> None:
        await self.request("PUT" if added else "DELETE",
                           f"/api/v1/servers/{snowflake(server)}/members/{snowflake(person)}/roles/{snowflake(role)}")

    async def kick_member(self, server: Any, person: Any) -> None:
        await self.request("DELETE", f"/api/v1/servers/{snowflake(server)}/members/{snowflake(person)}")

    async def set_member_ban(self, server: Any, person: Any, *, banned: bool = True) -> None:
        path = f"/api/v1/servers/{snowflake(server)}/bans/{snowflake(person)}"
        if banned:
            await self.request("PUT", path, json={})
        else:
            await self.request("DELETE", path)

    async def change_nickname(self, server: Any, person: Any, nickname: str | None) -> None:
        """Change a member's server nickname; None or an empty string clears it."""
        if nickname is not None and not isinstance(nickname, str):
            raise TypeError("nickname must be a string or None")
        await self.request("PATCH", f"/api/v1/servers/{snowflake(server)}/members/{snowflake(person)}",
                           json={"nick": nickname or ""})

    async def timeout_member(self, server: Any, person: Any, minutes: int) -> None:
        """Set a timeout in minutes (0 clears it; maximum 28 days)."""
        if type(minutes) is not int:
            raise TypeError("minutes must be an integer")
        if not 0 <= minutes <= 40320:
            raise ValueError("minutes must be between 0 and 40320")
        await self.request("PATCH", f"/api/v1/servers/{snowflake(server)}/members/{snowflake(person)}",
                           json={"quiet": minutes})

    async def clear_member_timeout(self, server: Any, person: Any) -> None:
        await self.timeout_member(server, person, 0)

    async def fetch_member(self, server: Any, person: Any) -> Member:
        server_id, person_id = snowflake(server), snowflake(person)
        data = await self.request("GET", f"/api/v1/servers/{server_id}/members/{person_id}")
        return self._model(Member, data, {"id": person_id, "server_id": server_id})

    async def replace_commands(self, commands: list[Any], *, server_id: Any = None,
                               app_id: Any = None) -> Any:
        app_id = app_id if app_id is not None else self.app_id
        if app_id is None:
            raise ValueError("Set MATADOR_APP_ID or pass app_id= to register commands")
        params = {"server": snowflake(server_id)} if server_id is not None else None
        return await self.request("PUT", f"/api/v1/apps/{snowflake(app_id)}/commands",
                                  params=params, json=serialize(commands))
