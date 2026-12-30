"""Models retain raw API fields to remain forward-compatible with Matador."""
from __future__ import annotations

import asyncio
from enum import Enum
from pathlib import Path
from typing import Any, Mapping, TYPE_CHECKING

from .errors import InteractionResponded, InvalidData, PermissionUnavailable
from .permissions import MemberPermissions, PermissionOverwrite, Permissions, permission_mask
from .ui import message_payload, serialize
from .utils import channel_mention, mention, role_mention, snowflake

if TYPE_CHECKING:
    from .client import Client


class Model:
    def __init__(self, client: Client, data: Mapping[str, Any]) -> None:
        if not isinstance(data, Mapping):
            raise InvalidData(f"Expected object for {type(self).__name__}")
        self._client = client
        self.raw = dict(data)

    @property
    def id(self) -> str:
        return snowflake(self.raw["id"])

    def get(self, name: str, default: Any = None) -> Any:
        return self.raw.get(name, default)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} id={self.raw.get('id')!r}>"


class User(Model):
    @property
    def name(self) -> str:
        return str(self.raw.get("name") or self.raw.get("username") or "")

    @property
    def bot(self) -> bool:
        value = self.raw.get("bot", self.raw.get("is_bot", False))
        return value is True or (type(value) is int and value == 1) or (
            isinstance(value, str) and value.lower() == "true"
        )

    @property
    def mention(self) -> str:
        return mention(self.id)


class Member(User):
    @property
    def user(self) -> User:
        return User(self._client, self.raw["user"] if isinstance(self.raw.get("user"), dict) else self.raw)

    @property
    def id(self) -> str:
        return self.user.id

    @property
    def name(self) -> str:
        return self.user.name

    @property
    def bot(self) -> bool:
        return self.user.bot

    @property
    def roles(self) -> list[Any]:
        return list(self.raw.get("roles") or [])


    @property
    def server_id(self) -> str | None:
        value = self.raw.get("server_id")
        return snowflake(value) if value is not None else None

    @property
    def nick(self) -> str | None:
        return self.raw.get("nick") or None

    @property
    def timeout_until(self) -> int | None:
        """Timeout expiry as a Unix timestamp in seconds, if provided."""
        value = self.raw.get("quiet")
        return int(value) if value else None

    def _require_server_id(self) -> str:
        server_id = self.server_id
        if server_id is None:
            raise ValueError("Member has no server ID; fetch it from a server first")
        return server_id

    async def fetch_permissions(self, *, channel: Any = None) -> MemberPermissions:
        """Fetch fresh member permissions from the current gateway role table."""
        return await self._client.fetch_member_permissions(self._require_server_id(), self.id, channel=channel)

    async def change_nickname(self, nickname: str | None) -> None:
        await self._client.change_nickname(self._require_server_id(), self.id, nickname)

    async def timeout(self, minutes: int) -> None:
        await self._client.timeout_member(self._require_server_id(), self.id, minutes)

    async def clear_timeout(self) -> None:
        await self.timeout(0)

    async def kick(self) -> None:
        await self._client.kick_member(self._require_server_id(), self.id)

    async def ban(self) -> None:
        await self._client.set_member_ban(self._require_server_id(), self.id)

    async def unban(self) -> None:
        await self._client.set_member_ban(self._require_server_id(), self.id, banned=False)


class ChannelKind(str, Enum):
    """Experimental channel kinds reported by the community Bot SDK."""
    text = "text"
    voice = "voice"
    category = "category"
    announcement = "announcement"
    forum = "forum"
    stage = "stage"


class Role(Model):
    @property
    def server_id(self) -> str | None:
        value = self.raw.get("server_id")
        return snowflake(value) if value is not None else None

    @property
    def name(self) -> str:
        return str(self.raw.get("name") or "")

    @property
    def mention(self) -> str:
        return role_mention(self.id)

    @property
    def permissions(self) -> Permissions | None:
        value = self.raw.get("permissions")
        return Permissions(int(permission_mask(value))) if value is not None else None

    @property
    def hoist(self) -> bool | None:
        return self.raw.get("hoist")

    @property
    def mentionable(self) -> bool | None:
        return self.raw.get("mentionable")

    @property
    def position(self) -> int | None:
        return self.raw.get("position")

    async def edit(self, *, name: str | None = None, permissions: int | str | None = None,
                   hoist: bool | None = None, mentionable: bool | None = None) -> None:
        if self.server_id is None:
            raise ValueError("Role has no server ID; use server.edit_role()")
        await self._client.edit_role(self.server_id, self, name=name, permissions=permissions,
                                     hoist=hoist, mentionable=mentionable)


class Channel(Model):
    @property
    def name(self) -> str:
        return str(self.raw.get("name") or "")

    @property
    def server_id(self) -> str | None:
        value = self.raw.get("server_id")
        return snowflake(value) if value is not None else None

    @property
    def mention(self) -> str:
        return channel_mention(self.id)

    @property
    def kind(self) -> str | None:
        return self.raw.get("kind")

    @property
    def parent_id(self) -> str | None:
        value = self.raw.get("parent_id")
        return snowflake(value) if value is not None else None

    @property
    def category(self) -> Channel | None:
        return self._client.get_channel(self.parent_id) if self.parent_id is not None else None

    @property
    def permission_overwrites(self) -> list[PermissionOverwrite] | None:
        """Explicit channel/category overwrites; None when unavailable."""
        rows = self.raw.get("overwrites")
        if rows is None:
            return None
        if not isinstance(rows, list):
            raise InvalidData("Invalid channel overwrites")
        result = []
        try:
            for row in rows:
                overwrite = PermissionOverwrite(row["target"], row["member"], row["allow"], row["deny"])
                overwrite.to_dict()  # reject malformed/overlapping masks
                result.append(overwrite)
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidData("Invalid channel overwrite") from exc
        return result

    async def history(self, **kwargs: Any) -> list[Message]:
        return await self._client.fetch_messages(self.id, **kwargs)

    async def pins(self) -> list[Message]:
        return await self._client.fetch_pins(self.id)

    async def trigger_typing(self) -> None:
        await self._client.trigger_typing(self.id)

    async def rename(self, name: str) -> None:
        await self._client.rename_channel(self, name)

    async def set_topic(self, topic: str) -> None:
        await self._client.set_channel_topic(self.id, topic)

    async def delete(self) -> None:
        await self._client.delete_channel(self.id)

    async def set_overwrite(self, overwrite: PermissionOverwrite) -> None:
        await self._client.set_channel_overwrite(self.id, overwrite)

    async def set_permissions(self, target: Any, *, member: bool | None = None,
                              **flags: bool | None) -> None:
        """Replace one overwrite on this channel/category with named tri-state flags.

        Unspecified flags become neutral; use delete_overwrite to remove the rule.
        For a raw member ID, pass member=True explicitly.
        """
        if member is None:
            member = isinstance(target, User)
        if isinstance(target, Role) and member or isinstance(target, User) and not member:
            raise ValueError("Overwrite target type does not match member flag")
        await self.set_overwrite(PermissionOverwrite.from_flags(target, member=member, **flags))

    async def delete_overwrite(self, target: Any) -> None:
        await self._client.delete_channel_overwrite(self.id, target)

    async def send(self, content: str | None = None, **kwargs: Any) -> Message | None:
        return await self._client.send_message(self.id, content, **kwargs)

    async def fetch_message(self, message_id: Any) -> Message:
        return await self._client.fetch_message(self.id, message_id)

    async def upload(self, path: str | Path, *, name: str | None = None) -> Any:
        return await self._client.upload_file(self.id, path, name=name)


class Server(Model):
    @property
    def owner_id(self) -> str | None:
        value = self.raw.get("owner_id")
        return snowflake(value) if value is not None else None

    @property
    def roles(self) -> list[Role]:
        """Role models from this server snapshot; not an authorization check."""
        rows = self.raw.get("roles")
        if not isinstance(rows, list):
            return []
        return [Role(self._client, {**row, "server_id": self.id})
                for row in rows if isinstance(row, dict) and "id" in row]

    def get_role(self, role: Any) -> Role | None:
        rid = snowflake(role)
        return next((r for r in self.roles if r.id == rid), None)

    def get_member(self, person: Any) -> Member | None:
        """Best-effort gateway membership cache; never use for authorization."""
        return self._client.get_member(self.id, person)

    async def fetch_member_permissions(self, person: Any, *, channel: Any = None) -> MemberPermissions:
        return await self._client.fetch_member_permissions(self.id, person, channel=channel)

    @property
    def name(self) -> str:
        return str(self.raw.get("name") or "")

    @property
    def channels(self) -> list[Channel]:
        return [ch for ch in self._client.channels if ch.server_id == self.id]

    async def create_channel(self, name: str, **kwargs: Any) -> Channel:
        return await self._client.create_channel(self.id, name, **kwargs)

    @property
    def categories(self) -> list[Channel]:
        return [channel for channel in self.channels if channel.kind == ChannelKind.category]

    async def create_category(self, name: str, **kwargs: Any) -> Channel:
        return await self._client.create_category(self.id, name, **kwargs)

    async def create_text_channel(self, name: str, *, category: Any = None, **kwargs: Any) -> Channel:
        if category is not None:
            kwargs["parent_id"] = snowflake(category)
        return await self.create_channel(name, kind=ChannelKind.text.value, **kwargs)

    async def create_voice_channel(self, name: str, *, category: Any = None, **kwargs: Any) -> Channel:
        if category is not None:
            kwargs["parent_id"] = snowflake(category)
        return await self.create_channel(name, kind=ChannelKind.voice.value, **kwargs)

    async def create_role(self, name: str, *, permissions: int | str = 0) -> Role:
        return await self._client.create_role(self.id, name, permissions=permissions)

    async def edit_role(self, role: Any, *, name: str | None = None,
                        permissions: int | str | None = None, hoist: bool | None = None,
                        mentionable: bool | None = None) -> None:
        await self._client.edit_role(self.id, role, name=name, permissions=permissions,
                                     hoist=hoist, mentionable=mentionable)

    async def reorder_roles(self, roles: list[Any]) -> None:
        await self._client.reorder_roles(self.id, roles)

    async def rename_role(self, role: Any, name: str) -> None:
        await self._client.rename_role(self.id, role, name)

    async def delete_role(self, role: Any) -> None:
        await self._client.delete_role(self.id, role)

    async def add_role(self, person: Any, role: Any) -> None:
        await self._client.set_member_role(self.id, person, role)

    async def remove_role(self, person: Any, role: Any) -> None:
        await self._client.set_member_role(self.id, person, role, added=False)

    async def kick(self, person: Any) -> None:
        await self._client.kick_member(self.id, person)

    async def ban(self, person: Any) -> None:
        await self._client.set_member_ban(self.id, person)

    async def unban(self, person: Any) -> None:
        await self._client.set_member_ban(self.id, person, banned=False)

    async def change_nickname(self, person: Any, nickname: str | None) -> None:
        await self._client.change_nickname(self.id, person, nickname)

    async def timeout(self, person: Any, minutes: int) -> None:
        await self._client.timeout_member(self.id, person, minutes)

    async def clear_timeout(self, person: Any) -> None:
        await self._client.clear_member_timeout(self.id, person)

    async def fetch_member(self, person: Any) -> Member:
        return await self._client.fetch_member(self.id, person)


class Message(Model):
    @property
    def content(self) -> str:
        value = self.raw.get("content")
        return value if isinstance(value, str) else ""

    @property
    def has_content(self) -> bool:
        """False when the protocol omitted or redacted the body."""
        return isinstance(self.raw.get("content"), str)

    @property
    def channel_id(self) -> str:
        return snowflake(self.raw["channel_id"])

    @property
    def author(self) -> User | None:
        author = self.raw.get("author")
        if isinstance(author, Mapping):
            data = dict(author)
            if isinstance(data.get("user"), Mapping):
                data = {**data, **data["user"]}
        else:
            data = {}
        candidate = data.get("id")
        if candidate is None:
            candidate = self.raw.get("author_id")
        if candidate is None and isinstance(author, (str, int)):
            candidate = author
        try:
            data["id"] = snowflake(candidate)
        except (TypeError, ValueError):
            return None
        if "bot" not in data and "author_bot" in self.raw:
            data["bot"] = self.raw["author_bot"]
        return User(self._client, data)

    @property
    def channel(self) -> Channel:
        return self._client.get_channel(self.channel_id) or Channel(self._client, {"id": self.channel_id})

    @property
    def server(self) -> Server | None:
        value = self.raw.get("server_id") or self.channel.server_id
        return self._client.get_server(value) if value is not None else None

    async def fetch_author_permissions(self) -> MemberPermissions:
        user = self.author
        if user is None:
            raise PermissionUnavailable("Message author identity is unavailable")
        return await self._client.fetch_actor_permissions(self.channel_id, user.id,
                                                          server=self.raw.get("server_id"))

    async def reply(self, content: str | None = None, **kwargs: Any) -> Message | None:
        return await self.channel.send(content, reply_to=self.id, **kwargs)

    async def delete(self) -> None:
        await self._client.delete_message(self.channel_id, self.id)

    async def pin(self) -> None:
        await self._client.set_message_pin(self.channel_id, self.id)

    async def unpin(self) -> None:
        await self._client.set_message_pin(self.channel_id, self.id, pinned=False)

    async def add_reaction(self, emoji: str) -> None:
        await self._client.set_reaction(self.channel_id, self.id, emoji)

    async def remove_reaction(self, emoji: str) -> None:
        await self._client.set_reaction(self.channel_id, self.id, emoji, added=False)

    async def edit(self, content: str | None = None, **kwargs: Any) -> Message | None:
        return await self._client.edit_message(self.channel_id, self.id, content, **kwargs)


class Interaction(Model):
    """An interaction has one initial response and may then be edited/deleted."""
    def __init__(self, client: Client, data: Mapping[str, Any]) -> None:
        super().__init__(client, data)
        self._responded = False
        self._updated = False
        self._response_lock = asyncio.Lock()

    @property
    def kind(self) -> str:
        return str(self.raw.get("kind") or "")

    @property
    def name(self) -> str:
        return str(self.raw.get("name") or "")

    @property
    def user(self) -> User | None:
        value = self.raw.get("user") or self.raw.get("person") or self.raw.get("author")
        return User(self._client, value) if isinstance(value, dict) else None

    @property
    def channel_id(self) -> str | None:
        value = self.raw.get("channel_id")
        if value is None and isinstance(self.raw.get("channel"), Mapping):
            value = self.raw["channel"].get("id")
        return snowflake(value) if value is not None else None

    @property
    def channel(self) -> Channel | None:
        channel_id = self.channel_id
        if channel_id is None:
            return None
        data = self.raw.get("channel")
        return self._client.get_channel(channel_id) or Channel(
            self._client, {"id": channel_id, **(data if isinstance(data, Mapping) else {})}
        )

    @property
    def server_id(self) -> str | None:
        value = self.raw.get("server_id")
        if value is None and isinstance(self.raw.get("server"), Mapping):
            value = self.raw["server"].get("id")
        return snowflake(value) if value is not None else None

    async def fetch_permissions(self) -> MemberPermissions:
        user, channel_id = self.user, self.channel_id
        if user is None or channel_id is None:
            raise PermissionUnavailable("Interaction identity or server channel is unavailable")
        return await self._client.fetch_actor_permissions(channel_id, user.id, server=self.server_id)

    @property
    def options(self) -> dict[str, Any]:
        value = self.raw.get("options") or {}
        if isinstance(value, dict):
            return dict(value)
        if isinstance(value, list):
            return {str(item["name"] if "name" in item else item["id"]): item.get("value")
                    for item in value if isinstance(item, dict) and ("name" in item or "id" in item)}
        raise InvalidData("Unexpected interaction options format")

    @property
    def values(self) -> list[Any]:
        return list(self.raw.get("values") or [])

    @property
    def responded(self) -> bool:
        return self._responded

    @property
    def _path(self) -> str:
        from .http import segment
        return f"/api/v1/interactions/{segment(self.id)}/{segment(self.raw['token'])}"

    async def respond(self, content: str | None = None, *,
                      private: bool | None = None, wait: bool | None = None,
                      update: bool | None = None, form: Any = None,
                      choices: Any = None, **kwargs: Any) -> Any:
        payload = message_payload(content, **kwargs)
        if "files" in payload or "reply_to" in payload:
            raise ValueError("Interaction response does not document files or reply_to")
        for key, value in (("private", private), ("wait", wait), ("update", update),
                           ("form", form), ("choices", choices)):
            if value is not None:
                payload[key] = serialize(value)
        async with self._response_lock:
            if self._responded:
                raise InteractionResponded("Use edit_response after the initial response")
            # The initial response has a five-second deadline, so don't auto-retry.
            result = await self._client.http.request("POST", self._path, auth=False,
                                                     json=payload, rate_retries=0)
            self._responded = True
            self._updated = bool(update)
            return result

    reply = respond
    send = respond

    async def defer(self, *, private: bool | None = None) -> Any:
        return await self.respond(wait=True, private=private)

    async def show_form(self, form: Any) -> Any:
        return await self.respond(form=form)

    async def suggest(self, choices: Any) -> Any:
        return await self.respond(choices=choices)

    async def edit_response(self, content: str | None = None, **kwargs: Any) -> Any:
        async with self._response_lock:
            if not self._responded:
                raise InteractionResponded("Send an initial response first")
            payload = message_payload(content, **kwargs)
            if "files" in payload or "reply_to" in payload:
                raise ValueError("Interaction response does not document files or reply_to")
            if self._updated:
                payload["update"] = True
            return await self._client.http.request("PATCH", self._path, auth=False, json=payload)

    async def delete_response(self) -> Any:
        async with self._response_lock:
            if not self._responded:
                raise InteractionResponded("Send an initial response first")
            return await self._client.http.request("DELETE", self._path, auth=False)
