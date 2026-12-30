"""High-level asynchronous client and documented bot REST operations."""
from __future__ import annotations

import asyncio
import inspect
import logging
import mimetypes
import os
import re
from collections import defaultdict
from dataclasses import replace
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any

import aiohttp

from .errors import InvalidData, MatadorException, PermissionUnavailable, HTTPException
from .gateway import Gateway
from .http import DEFAULT_URL, HTTPClient, segment
from .models import Channel, ChannelKind, Interaction, Member, Message, Role, Server, User
from .permissions import MemberPermissions, PermissionOverwrite, Permissions, permission_mask
from ._permission_state import ServerPermissionState
from .ui import message_payload, serialize
from .utils import snowflake
from .resources import ResourceAPI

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


class Client(ResourceAPI):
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
        self._members: dict[str, dict[str, Member]] = {}
        # Permission evidence is immutable and separate from mutable public
        # model.raw values. Only trusted complete gateway payloads populate it.
        self._permission_states: dict[str, ServerPermissionState] = {}
        self._permission_revisions: dict[str, int] = {}
        self._permission_generation = 0
        self._permission_pending: dict[str, int] = {}

    @classmethod
    def from_env(cls, **kwargs: Any) -> Client:
        return cls(**kwargs)

    @property
    def channels(self) -> list[Channel]:
        return list(self._channels.values())

    @property
    def servers(self) -> list[Server]:
        return list(self._servers.values())

    @property
    def guilds(self) -> list[Server]:
        return self.servers

    def get_guild(self, guild_id: Any) -> Server | None:
        return self.get_server(guild_id)

    def get_channel(self, channel_id: Any) -> Channel | None:
        return self._channels.get(snowflake(channel_id))

    def get_server(self, server_id: Any) -> Server | None:
        return self._servers.get(snowflake(server_id))

    @property
    def users(self) -> list[User]:
        cached = {member.id: member.user for members in self._members.values() for member in members.values()}
        if self.user is not None:
            cached[self.user.id] = self.user
        return list(cached.values())

    def get_user(self, user_id: Any) -> User | None:
        uid = snowflake(user_id)
        return next((user for user in self.users if user.id == uid), None)

    def get_member(self, server: Any, person: Any) -> Member | None:
        """Best-effort gateway member cache. Never an authorization source."""
        return self._members.get(snowflake(server), {}).get(snowflake(person))

    def get_role(self, server: Any, role: Any) -> Role | None:
        model = self.get_server(server)
        return model.get_role(role) if model is not None else None

    def get_server_for_channel(self, channel: Any, *, server: Any = None) -> Server | None:
        """Return a gateway-verified server/channel pair, or None.

        This proves scope, not that a member can view/send in that channel.
        """
        if not self.is_ready():
            return None
        try:
            cid = snowflake(channel)
            cached = self.get_channel(cid)
            guild = cached.server_id if cached else None
            if guild is None or (server is not None and guild != snowflake(server)):
                return None
            state = self._permission_states.get(guild)
            if state is None or cid not in state.channels:
                return None
            return self.get_server(guild)
        except (KeyError, TypeError, ValueError):
            return None

    async def fetch_verified_member(self, server: Any, person: Any, *,
                                       channel: Any = None, timeout: float = 8) -> tuple[Member, MemberPermissions]:
        """Resolve current server permissions using Bot GET member + live gateway roles.

        No cached member can authorize a request. Channel, if supplied, is a
        server-scope check, NOT channel-effective permission resolution.
        Missing data, disconnects, HTTP failures or races fail closed.
        """
        guild, uid = snowflake(server), snowflake(person)
        cid = snowflake(channel) if channel is not None else None
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        # Retry once if a relevant gateway event races the REST read.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        reason = "missing gateway scope or pending write"
        for _ in range(3):
            state = self._permission_states.get(guild)
            rev = self._permission_revisions.get(guild, 0)
            if (not self.is_ready() or state is None or self._permission_pending.get(guild)
                    or (cid is not None and cid not in state.channels)):
                break
            try:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    break
                member = await asyncio.wait_for(self.fetch_member(guild, uid), remaining)
                if (not self.is_ready() or self._permission_states.get(guild) is not state
                        or self._permission_revisions.get(guild, 0) != rev
                        or self._permission_pending.get(guild)):
                    reason = "gateway revision changed during member lookup"
                    continue
                return member, state.resolve(member, uid)
            except (MatadorException, aiohttp.ClientError, OSError, asyncio.TimeoutError,
                    AttributeError, KeyError, TypeError, ValueError) as exc:
                reason = f"HTTP {exc.status}" if isinstance(exc, HTTPException) else type(exc).__name__
                break
        log.debug("Permission resolution unavailable: server=%s reason=%s", guild, reason)
        raise PermissionUnavailable("Current member permissions could not be verified")

    async def fetch_member_permissions(self, server: Any, person: Any, *,
                                       channel: Any = None, timeout: float = 8) -> MemberPermissions:
        """Return a fresh, gateway-scoped server permission snapshot."""
        _, permissions = await self.fetch_verified_member(server, person, channel=channel, timeout=timeout)
        return permissions

    def permission_revision(self, server: Any) -> tuple[int, int]:
        """Opaque equality token for detecting races between permission reads."""
        guild = snowflake(server)
        return (self._permission_generation, self._permission_revisions.get(guild, 0))

    def has_verified_roles(self, server: Any) -> bool:
        state = self._permission_states.get(snowflake(server))
        return bool(self.is_ready() and state and state.roles_valid and
                    not self._permission_pending.get(state.server_id))

    def is_safe_self_role(self, server: Any, role: Any) -> bool:
        """Check a zero-permission role against immutable channel overwrite evidence."""
        guild, rid = snowflake(server), snowflake(role)
        state = self._permission_states.get(guild)
        return bool(self.has_verified_roles(guild) and state and state.safe_self_role(rid))

    def _invalidate_roles(self, guild: str) -> None:
        state = self._permission_states.get(guild)
        if state is not None:
            self._permission_states[guild] = replace(state, roles=(), roles_valid=False)
        self._bump_permission_revision(guild)


    async def fetch_actor_permissions(self, channel: Any, person: Any, *,
                                      server: Any = None, timeout: float = 8) -> MemberPermissions:
        """Resolve permissions only in a verified gateway server channel."""
        model = self.get_server_for_channel(channel, server=server)
        if model is None:
            raise PermissionUnavailable("Current server/channel scope could not be verified")
        state = self._permission_states.get(model.id)
        # The owner is independent of role assignment. For an authenticated
        # message/interaction User with an explicit human flag, current owner
        # + channel scope is sufficient evidence without a member REST lookup.
        # Never take this path for an arbitrary ID, or use it for a non-owner.
        if (isinstance(person, User) and not isinstance(person, Member)
                and person._client is self and person.raw.get("bot") is False
                and state is not None and person.id == state.owner_id):
            return MemberPermissions(model.id, person.id, state.owner_id,
                                     frozenset(), Permissions.NONE, 0, False)
        return await self.fetch_member_permissions(model.id, person, channel=channel, timeout=timeout)

    async def _role_write(self, guild: str, action: Coroutine, confirmed: Callable) -> Any:
        """Do not authorize from a pre-write role table while a mutation is in flight."""
        self._permission_pending[guild] = self._permission_pending.get(guild, 0) + 1
        self._bump_permission_revision(guild)
        try:
            result = await action
            state = self._permission_states.get(guild)
            if state is not None:
                try:
                    valid = confirmed(state, result)
                except (AttributeError, KeyError, TypeError, ValueError):
                    valid = False
                if not valid:
                    self._invalidate_roles(guild)
            return result
        except BaseException as exc:
            # A rejected request cannot change roles; a lost/ambiguous reply can.
            if not isinstance(exc, HTTPException) or exc.status >= 500 or exc.status == 408:
                self._invalidate_roles(guild)
            raise
        finally:
            count = self._permission_pending[guild] - 1
            if count:
                self._permission_pending[guild] = count
            else:
                self._permission_pending.pop(guild, None)
            self._bump_permission_revision(guild)

    async def _membership_write(self, guild: str, user: str, action: Coroutine) -> Any:
        self._permission_pending[guild] = self._permission_pending.get(guild, 0) + 1
        self._bump_permission_revision(guild)
        before = self.get_member(guild,user)
        try:
            return await action
        finally:
            # Do not retain stale cached membership if no update arrived.
            if self.get_member(guild,user) is before:
                self._members.get(guild, {}).pop(user, None)
            count = self._permission_pending[guild] - 1
            if count:
                self._permission_pending[guild] = count
            else:
                self._permission_pending.pop(guild, None)
            self._bump_permission_revision(guild)

    def _bump_permission_revision(self, guild: str) -> None:
        self._permission_revisions[guild] = self._permission_revisions.get(guild, 0) + 1

    def _invalidate_permissions(self, guild: str | None = None) -> None:
        if guild is None:
            self._permission_generation += 1
            self._permission_states.clear()
            self._permission_revisions.clear()
        else:
            self._permission_states.pop(guild, None)
            self._bump_permission_revision(guild)

    def _cache_member(self, guild: str, row: Any) -> Member:
        if not isinstance(row, dict) or not isinstance(row.get("user"), dict):
            raise InvalidData("Missing member identity")
        if row.get("server_id") is not None and snowflake(row["server_id"]) != guild:
            raise InvalidData("Member belongs to another server")
        model = Member(self, {**row, "server_id": guild})
        self._members.setdefault(guild, {})[model.id] = model
        return model

    def _apply_server_snapshot(self, data: Any, *, ready: bool = False) -> tuple[Server | None, Server | None]:
        guild = snowflake(data["id"])
        before = self._servers.get(guild)
        try:
            state = ServerPermissionState.from_server(data)
            # A channel ID must never be attributed to two servers.
            if any(state.channels & other.channels for sid, other in self._permission_states.items() if sid != guild):
                self._invalidate_permissions()
                raise ValueError("Conflicting channel scope")
        except (AttributeError, KeyError, TypeError, ValueError):
            state = None
        if state is None:
            self._invalidate_permissions(guild)
            if not ready:
                # An incomplete update is not a patch for permissions.
                return before, None
        else:
            self._permission_states[guild] = state
            self._bump_permission_revision(guild)
        server = Server(self, data)
        channels = {}
        for row in _objects(data.get("channels")):
            try:
                channel = Channel(self, {"server_id": guild, **row})
                if channel.server_id != guild:
                    continue
                channels[channel.id] = channel
            except (KeyError, TypeError, ValueError):
                continue
        self._channels = {cid: ch for cid, ch in self._channels.items() if ch.server_id != guild}
        self._channels.update(channels)
        self._servers[guild] = server
        # Live SERVER_UPDATE has members=[] even when the server has members.
        # Preserve the roster on that event; only READY seeds it.
        if ready:
            self._members[guild] = {}
            rows = data.get("members")
            if isinstance(rows, list):
                for row in rows:
                    try:
                        self._cache_member(guild, row)
                    except (InvalidData, KeyError, TypeError, ValueError):
                        continue
        return before, server

    def _apply_channel_event(self, kind: str, data: Any) -> Channel | None:
        guild, cid = snowflake(data["server_id"]), snowflake(data["id"])
        server = self.get_server(guild)
        if server is None:
            return None
        before = self._channels.get(cid)
        if before is not None and before.server_id != guild:
            self._invalidate_permissions()
            return None
        state = self._permission_states.get(guild)
        if kind == "CHANNEL_CREATE":
            channel = Channel(self, data)
            self._channels[cid] = channel
        else:
            channel = before
            self._channels.pop(cid, None)
        rows = server.raw.get("channels")
        if isinstance(rows, list):
            rows = [r for r in rows if isinstance(r, dict) and str(r.get("id")) != cid]
            if kind == "CHANNEL_CREATE":
                rows.append(dict(data))
            server.raw["channels"] = rows
        if state is not None:
            self._permission_states[guild] = state.with_channel(cid, kind == "CHANNEL_CREATE", data)
        self._bump_permission_revision(guild)
        return channel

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
        wire_kind = kind
        kind = _wire_event_name(kind)
        if re.fullmatch(r"[A-Z0-9_]{1,80}", kind):
            self.gateway_event_counts[kind] += 1
            self._debug(f"gateway event={kind} count={self.gateway_event_counts[kind]}")
        if kind == "READY":
            self.ready_data = data
            self._read_identity(data)
            self._ready.clear()
            self._channels.clear()
            self._servers.clear()
            self._members.clear()
            self._invalidate_permissions()
            if isinstance(data, dict):
                for info in _objects(data.get("servers")):
                    try:
                        self._apply_server_snapshot(info, ready=True)
                    except (InvalidData, KeyError, ValueError, TypeError):
                        continue
                for info in _objects(data.get("channels")):
                    try:
                        channel = Channel(self, info)
                        if channel.id not in self._channels:
                            self._channels[channel.id] = channel
                    except (KeyError, ValueError, TypeError):
                        continue
                for info in _objects(data.get("dms")):
                    try:
                        channel = Channel(self, info)
                        if channel.id not in self._channels:
                            self._channels[channel.id] = channel
                    except (KeyError, ValueError, TypeError):
                        continue
            self._debug(f"ready: app_id={self.app_id}, bot_user={self.user.id if self.user else None}, "
                        f"servers={len(self._servers)}, channels={len(self._channels)}")
            self._ready.set()
            self.dispatch("raw_event", wire_kind, data)
            self.dispatch("ready")
            return
        # Apply authorization-critical events synchronously before raw listeners
        # or wait_for predicates run. Preserve old raw event signatures.
        typed_event = None
        if kind in ("SERVER_UPDATE", "SERVER_CREATE", "SERVER_JOIN"):
            try:
                before, after = self._apply_server_snapshot(data, ready=kind != "SERVER_UPDATE")
                if after is not None:
                    typed_event = ("server_updated", before, after) if before else ("guild_join", after)
            except (AttributeError, InvalidData, KeyError, TypeError, ValueError):
                self._invalidate_permissions()
        elif kind == "MEMBER_UPDATE":
            try:
                guild = snowflake(data["server_id"])
                if self.get_server(guild) is not None:
                    self._bump_permission_revision(guild)
                    member = self._cache_member(guild, data["member"])
                    typed_event = ("member_updated", member)
            except (AttributeError, InvalidData, KeyError, TypeError, ValueError):
                # A malformed event cannot be used to refresh cached members.
                self._members.clear()
                # No role or ownership changes are implied by a bad member row.
                for guild in self._permission_states:
                    self._bump_permission_revision(guild)
        elif kind in ("CHANNEL_CREATE", "CHANNEL_DELETE"):
            # Live guild create/delete payloads have server_id. DMs are not
            # permission snapshots and do not affect server authorization.
            try:
                if isinstance(data, dict) and data.get("server_id") is not None:
                    channel = self._apply_channel_event(kind, data)
                    if channel is not None:
                        typed_event = ("channel_created" if kind == "CHANNEL_CREATE" else "channel_deleted", channel)
                elif isinstance(data, dict) and data.get("id") is not None:
                    channel = self.get_channel(data["id"])
                    if channel is not None and channel.server_id is not None:
                        self._invalidate_permissions(channel.server_id)
            except (AttributeError, InvalidData, KeyError, TypeError, ValueError):
                self._invalidate_permissions()
        elif kind in ("SERVER_DELETE", "SERVER_LEAVE", "SERVER_REMOVE"):
            # Unverified aliases: only use to invalidate, not authorize.
            try:
                guild = snowflake(data.get("server_id") or data["id"])
                self._invalidate_permissions(guild)
                self._servers.pop(guild, None)
                self._members.pop(guild, None)
                self._channels = {cid: ch for cid, ch in self._channels.items() if ch.server_id != guild}
            except (AttributeError, KeyError, TypeError, ValueError):
                self._invalidate_permissions()
        elif kind in ("ROLE_UPDATE", "ROLE_CREATE", "ROLE_DELETE", "SERVER_ROLE_UPDATE",
                      "SERVER_ROLE_CREATE", "SERVER_ROLE_DELETE", "CHANNEL_UPDATE"):
            # Other possible partial events have no verified complete role
            # contract. Never keep granting access from the previous table.
            try:
                guild = snowflake(data["server_id"])
                if kind == "CHANNEL_UPDATE":
                    self._invalidate_permissions(guild)
                else:
                    self._invalidate_roles(guild)
            except (AttributeError, KeyError, TypeError, ValueError):
                self._invalidate_permissions()
        elif kind in ("MEMBER_JOIN", "MEMBER_LEAVE", "MEMBER_ADD", "MEMBER_REMOVE",
                      "SERVER_MEMBER_JOIN", "SERVER_MEMBER_LEAVE", "SERVER_MEMBER_UPDATE"):
            try:
                guild = snowflake(data["server_id"])
                if self.get_server(guild) is not None:
                    self._bump_permission_revision(guild)
                    self._members.pop(guild, None)
            except (AttributeError, KeyError, TypeError, ValueError):
                self._invalidate_permissions()
        self.dispatch("raw_event", wire_kind, data)
        if typed_event is not None:
            self.dispatch(typed_event[0], *typed_event[1:])
            if typed_event[0] == "server_updated":
                self.dispatch("guild_update", *typed_event[1:])
            elif typed_event[0] == "channel_created":
                self.dispatch("guild_channel_create", *typed_event[1:])
            elif typed_event[0] == "channel_deleted":
                self.dispatch("guild_channel_delete", *typed_event[1:])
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
        def read():
            with path.open("rb") as stream:
                data = stream.read(25_000_001)
            if not 1 <= len(data) <= 25_000_000:
                raise ValueError("File must be between 1 and 25000000 bytes")
            return data
        data = await asyncio.to_thread(read)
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
            if isinstance(overwrites, Mapping):
                rules = []
                for target, rule in overwrites.items():
                    if not isinstance(target, (Role, User)) or not isinstance(rule, PermissionOverwrite):
                        raise TypeError("Use Role/User keys and PermissionOverwrite values")
                    if isinstance(target, (Role, Member)) and target.server_id not in (None, server_id):
                        raise ValueError("Overwrite target belongs to another server")
                    rules.append(rule.for_target(target, member=isinstance(target, User)))
                overwrites = rules
            payload["overwrites"] = serialize(overwrites)
        data = await self.request("POST", f"/api/v1/servers/{server_id}/channels", json=payload)
        channel = self._created_resource(Channel, data, {"server_id": server_id, **payload})
        cached = self.get_channel(channel.id)
        if cached is not None and cached.server_id == server_id and "overwrites" in cached.raw:
            return cached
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
        model = self._channels.pop(channel_id, None)
        if model is not None and model.server_id in self._permission_states:
            guild = model.server_id
            self._permission_states[guild] = self._permission_states[guild].with_channel(channel_id, False)
            self._bump_permission_revision(guild)

    async def _overwrite_write(self, channel: Any, method: str, target: str, **kwargs: Any) -> None:
        cid = snowflake(channel)
        model = self.get_channel(cid)
        guild = model.server_id if model else None
        before = self._permission_states.get(guild) if guild else None
        if guild:
            self._permission_pending[guild] = self._permission_pending.get(guild, 0) + 1
            self._bump_permission_revision(guild)
        try:
            await self.request(method, f"/api/v1/channels/{cid}/overwrites/{target}", **kwargs)
        finally:
            if guild:
                # A full SERVER_UPDATE can confirm state while the write is pending.
                if self._permission_states.get(guild) is before and before is not None:
                    self._permission_states[guild] = before.with_channel(cid, True)
                count = self._permission_pending[guild] - 1
                if count:
                    self._permission_pending[guild] = count
                else:
                    self._permission_pending.pop(guild, None)
                self._bump_permission_revision(guild)

    async def set_channel_overwrite(self, channel: Any, overwrite: PermissionOverwrite) -> None:
        data = overwrite.to_dict()
        await self._overwrite_write(channel, "PUT", data["target"], json=data)

    async def delete_channel_overwrite(self, channel: Any, target: Any) -> None:
        await self._overwrite_write(channel, "DELETE", snowflake(target))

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
        data = await self._role_write(server_id,
            self.request("POST", f"/api/v1/servers/{server_id}/roles", json={"name": name, "permissions": mask}),
            lambda state, result: state.role_mask(snowflake(result["id"] if isinstance(result, dict) else result)) == int(mask))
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
        action = self.request("PATCH", f"/api/v1/servers/{server_id}/roles/{role_id}", json=payload)
        if permissions is not None:
            await self._role_write(server_id, action,
                                   lambda state, _: state.role_mask(role_id) == int(payload["permissions"]))
        else:
            await action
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
        await self._role_write(server_id,
            self.request("PUT", f"/api/v1/servers/{server_id}/roles", json=ids),
            lambda state, _: [rid for rid, _, _ in state.roles if rid in ids] == ids)

    async def delete_role(self, server: Any, role: Any) -> None:
        guild, rid = snowflake(server), snowflake(role)
        if isinstance(role, Role) and role.server_id not in (None, guild):
            raise ValueError("Role belongs to another server")
        await self._role_write(guild, self.request("DELETE", f"/api/v1/servers/{guild}/roles/{rid}"),
                               lambda state, _: state.role_mask(rid) is None)

    async def set_member_role(self, server: Any, person: Any, role: Any, *, added: bool = True) -> None:
        guild, uid, rid = snowflake(server), snowflake(person), snowflake(role)
        if isinstance(role, Role) and role.server_id not in (None, guild):
            raise ValueError("Role belongs to another server")
        if isinstance(person, Member) and person.server_id not in (None, guild):
            raise ValueError("Member belongs to another server")
        await self._membership_write(guild, uid, self.request("PUT" if added else "DELETE",
                           f"/api/v1/servers/{guild}/members/{uid}/roles/{rid}"))

    async def kick_member(self, server: Any, person: Any) -> None:
        guild, uid = snowflake(server), snowflake(person)
        if isinstance(person, Member) and person.server_id not in (None, guild):
            raise ValueError("Member belongs to another server")
        await self._membership_write(guild, uid, self.request("DELETE", f"/api/v1/servers/{guild}/members/{uid}"))

    async def set_member_ban(self, server: Any, person: Any, *, banned: bool = True) -> None:
        guild, uid = snowflake(server), snowflake(person)
        if isinstance(person, Member) and person.server_id not in (None, guild):
            raise ValueError("Member belongs to another server")
        path = f"/api/v1/servers/{guild}/bans/{uid}"
        action = self.request("PUT", path, json={}) if banned else self.request("DELETE", path)
        await self._membership_write(guild, uid, action)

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
        member = self._model(Member, data, {"server_id": server_id})
        try:
            if member.id != person_id or member.server_id != server_id:
                raise ValueError("Mismatched identity or server")
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidData("Member response has an unexpected identity or server") from exc
        return member

    async def replace_commands(self, commands: list[Any], *, server_id: Any = None,
                               app_id: Any = None) -> Any:
        app_id = app_id if app_id is not None else self.app_id
        if app_id is None:
            raise ValueError("Set MATADOR_APP_ID or pass app_id= to register commands")
        params = {"server": snowflake(server_id)} if server_id is not None else None
        return await self.request("PUT", f"/api/v1/apps/{snowflake(app_id)}/commands",
                                  params=params, json=serialize(commands))
