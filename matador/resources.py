"""Additional Bot-authenticated REST resources.

The 0.4 API inventory documents which routes were exercised live. Methods
without a confirmed live result are explicitly experimental; no user session
or browser credentials are used. Responses with evolving schemas remain JSON.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .errors import InvalidData
from .http import segment
from .utils import snowflake
from .ui import message_payload, serialize


def _rows(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise InvalidData("Expected a list of resource objects")
    return data


def _name(name: str) -> str:
    if not isinstance(name, str) or not name.strip() or any(ord(c) < 32 for c in name):
        raise ValueError("Expected a nonempty resource name without control characters")
    return name


class ResourceAPI:
    """Mixin implementing extended, independently scoped Matador resources."""

    async def _server_resource(self, server: Any, resource: str) -> Any:
        return await self.request("GET", f"/api/v1/servers/{snowflake(server)}/{resource}")

    async def fetch_invites(self, server: Any) -> list[dict[str, Any]]:
        return _rows(await self._server_resource(server, "invites"))

    async def create_invite(self, server: Any) -> dict[str, Any]:
        guild = snowflake(server)
        data = await self.request("POST", f"/api/v1/servers/{guild}/invites", json={})
        if not isinstance(data, dict) or snowflake(data.get("server_id")) != guild or not data.get("code"):
            raise InvalidData("Unexpected invite receipt")
        return data

    async def fetch_invite(self, code: str) -> Any:
        """Experimental invite metadata lookup."""
        return await self.request("GET", f"/api/v1/invites/{segment(code)}")

    async def delete_invite(self, code: str) -> None:
        await self.request("DELETE", f"/api/v1/invites/{segment(code)}")

    async def fetch_webhooks(self, server: Any) -> list[dict[str, Any]]:
        return _rows(await self._server_resource(server, "hooks"))

    async def create_webhook(self, server: Any, channel: Any, name: str) -> dict[str, Any]:
        guild, cid = snowflake(server), snowflake(channel)
        cached = self.get_channel(cid)
        if cached is not None and cached.server_id not in (None, guild):
            raise ValueError("Webhook channel belongs to another server")
        data = await self.request("POST", f"/api/v1/servers/{guild}/hooks",
                                  json={"channel_id": cid, "name": _name(name)})
        if not isinstance(data, dict) or not isinstance(data.get("hook"), dict):
            raise InvalidData("Unexpected webhook receipt")
        if snowflake(data["hook"].get("channel_id")) != cid:
            raise InvalidData("Webhook channel mismatch")
        return data  # contains a secret path; do not log it

    async def edit_webhook(self, hook: Any, *, name: str) -> Any:
        """Experimental webhook rename."""
        return await self.request("PATCH", f"/api/v1/hooks/{snowflake(hook)}", json={"name": _name(name)})

    async def rotate_webhook_token(self, hook: Any) -> Any:
        """Experimental: replaces the secret webhook address; do not log the receipt."""
        return await self.request("POST", f"/api/v1/hooks/{snowflake(hook)}/key")

    async def delete_webhook(self, hook: Any) -> None:
        await self.request("DELETE", f"/api/v1/hooks/{snowflake(hook)}")

    async def fetch_audit_log(self, server: Any) -> list[dict[str, Any]]:
        return _rows(await self._server_resource(server, "audit"))

    async def fetch_server_apps(self, server: Any) -> list[dict[str, Any]]:
        return _rows(await self._server_resource(server, "apps"))

    async def fetch_bans(self, server: Any) -> list[dict[str, Any]]:
        return _rows(await self._server_resource(server, "bans"))

    async def fetch_reports(self, server: Any) -> list[dict[str, Any]]:
        return _rows(await self._server_resource(server, "reports"))

    async def close_report(self, server: Any, report: Any) -> None:
        """Experimental: close a native moderation report."""
        await self.request("DELETE", f"/api/v1/servers/{snowflake(server)}/reports/{snowflake(report)}")

    async def fetch_filters(self, server: Any) -> dict[str, Any]:
        data = await self._server_resource(server, "filters")
        if not isinstance(data, dict):
            raise InvalidData("Expected filter settings")
        return data

    async def replace_filters(self, server: Any, settings: Mapping[str, Any]) -> None:
        """Experimental: replace the complete filter configuration, not a patch."""
        required = {"words", "invites", "links", "mentions", "quiet", "exempt"}
        if not isinstance(settings, Mapping) or not required <= settings.keys():
            raise ValueError("Supply a complete filter settings object from fetch_filters")
        await self.request("PUT", f"/api/v1/servers/{snowflake(server)}/filters", json=serialize(settings))

    async def fetch_listing(self, server: Any) -> dict[str, Any]:
        data = await self._server_resource(server, "listing")
        if not isinstance(data, dict):
            raise InvalidData("Expected discovery listing object")
        return data

    async def fetch_threads(self, channel: Any) -> list[dict[str, Any]]:
        return _rows(await self.request("GET", f"/api/v1/channels/{snowflake(channel)}/threads"))

    async def create_thread(self, channel: Any, name: str, *, content: str | None = None,
                            message: Any = None, **kwargs: Any) -> Any:
        from .models import Thread
        cid = snowflake(channel)
        if message is not None:
            if content is not None or kwargs:
                raise ValueError("Use a first message or an existing message, not both")
            data = await self.request("POST", f"/api/v1/channels/{cid}/messages/{snowflake(message)}/thread",
                                      json={"name": _name(name)})
        else:
            first = message_payload(content, **kwargs)
            if not first:
                raise ValueError("A thread requires a first message")
            data = await self.request("POST", f"/api/v1/channels/{cid}/threads",
                                      json={"name": _name(name), "first": first})
        return self._created_resource(Thread, data, {"parent_id": cid, "name": name, "kind": "thread"})

    async def edit_thread(self, thread: Any, *, name: str) -> None:
        """Experimental thread rename."""
        await self.request("PATCH", f"/api/v1/threads/{snowflake(thread)}", json={"name": _name(name)})

    async def join_thread(self, thread: Any) -> None:
        """Experimental thread membership."""
        await self.request("PUT", f"/api/v1/threads/{snowflake(thread)}/me")

    async def leave_thread(self, thread: Any) -> None:
        """Experimental thread membership."""
        await self.request("DELETE", f"/api/v1/threads/{snowflake(thread)}/me")

    async def delete_thread(self, thread: Any) -> None:
        await self.request("DELETE", f"/api/v1/threads/{snowflake(thread)}")

    async def fetch_channel_commands(self, channel: Any) -> list[dict[str, Any]]:
        return _rows(await self.request("GET", f"/api/v1/channels/{snowflake(channel)}/commands"))

    def _application(self, app_id: Any = None) -> str:
        value = app_id if app_id is not None else self.app_id
        if value is None:
            raise ValueError("Set MATADOR_APP_ID or pass app_id=")
        return snowflake(value)

    async def fetch_commands(self, *, app_id: Any = None, server_id: Any = None) -> list[dict[str, Any]]:
        return _rows(await self.request("GET", f"/api/v1/apps/{self._application(app_id)}/commands",
                            params={"server": snowflake(server_id)} if server_id is not None else None))

    async def create_command(self, command: Any, *, app_id: Any = None, server_id: Any = None) -> Any:
        return await self.request("POST", f"/api/v1/apps/{self._application(app_id)}/commands",
                                  json=serialize(command),
                                  params={"server": snowflake(server_id)} if server_id is not None else None)

    async def delete_command(self, command_id: Any, *, app_id: Any = None, server_id: Any = None) -> None:
        await self.request("DELETE", f"/api/v1/apps/{self._application(app_id)}/commands/{snowflake(command_id)}",
                           params={"server": snowflake(server_id)} if server_id is not None else None)

    async def open_dm(self, *users: Any) -> Any:
        """Experimental DM creation. Returns the provider receipt, not proof of recipients."""
        ids = [snowflake(user) for user in users]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("Supply distinct recipient IDs")
        return await self.request("POST", "/api/v1/dms", json={"users": ids})

    async def search_messages(self, channel: Any, query: str, *, before: Any = None) -> Any:
        """Experimental channel-scoped search."""
        params = {"channel": snowflake(channel), "q": _name(query)}
        if before is not None:
            params["before"] = snowflake(before)
        return await self.request("GET", "/api/v1/search", params=params)

    async def fetch_message_edits(self, channel: Any, message: Any) -> Any:
        """Experimental native edit history."""
        return await self.request("GET", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/edits")

    async def fetch_repost(self, channel: Any, message: Any) -> Any:
        """Experimental repost metadata."""
        return await self.request("GET", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/repost")

    async def forward_message(self, channel: Any, message: Any, destinations: list[Any]) -> None:
        """Experimental native message forwarding."""
        ids = [snowflake(value) for value in destinations]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("Supply distinct destination IDs")
        await self.request("POST", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/forward",
                           json={"to": ids})

    async def vote(self, channel: Any, message: Any, choices: list[int]) -> None:
        """Experimental native poll voting with zero-based choice indices."""
        if any(type(n) is not int or n < 0 for n in choices) or len(choices) != len(set(choices)):
            raise ValueError("Expected distinct nonnegative choice indices")
        await self.request("PUT", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/votes",
                           json={"choices": choices})

    async def publish_message(self, channel: Any, message: Any) -> None:
        """Experimental announcement publishing."""
        await self.request("POST", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/publish")

    async def remove_previews(self, channel: Any, message: Any) -> None:
        """Experimental preview removal."""
        await self.request("DELETE", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/previews")

    async def follow_channel(self, channel: Any, target: Any) -> None:
        """Experimental announcement channel follow route."""
        await self.request("POST", f"/api/v1/channels/{snowflake(channel)}/follow", json={"target": snowflake(target)})

    async def fetch_profile(self) -> dict[str, Any]:
        """Fetch the currently authenticated Bot profile, never a user-token session."""
        data = await self.request("GET", "/api/v1/me")
        if not isinstance(data, dict):
            raise InvalidData("Expected a profile object")
        return data

    async def fetch_feed(self, *, view: str | None = None, after: str | None = None) -> Any:
        return await self.request("GET", "/api/v1/feed", params={
            k: v for k, v in {"view": view, "after": after}.items() if v is not None})

    async def fetch_activity(self, *, only: str | None = None) -> Any:
        return await self.request("GET", "/api/v1/activity", params={"only": only} if only is not None else None)

    async def fetch_unread_activity(self) -> Any:
        return await self.request("GET", "/api/v1/activity/unread")

    async def edit_profile(self, **fields: Any) -> None:
        """Experimental Bot profile patch; explicit known keys only."""
        if not fields or set(fields) - {"name", "bio", "avatar", "banner", "status"}:
            raise ValueError("Unsupported profile field")
        await self.request("PATCH", "/api/v1/me", json=fields)

    async def rename_server(self, server: Any, name: str) -> None:
        """Experimental server rename."""
        await self.request("PATCH", f"/api/v1/servers/{snowflake(server)}", json={"name": _name(name)})

    async def create_custom_emoji(self, server: Any, *, name: str, picture: str) -> Any:
        """Experimental: picture is an existing Matador media key, not a URL."""
        return await self.request("POST", f"/api/v1/servers/{snowflake(server)}/emoji",
                                  json={"name": _name(name), "picture": _name(picture)})

    async def delete_custom_emoji(self, server: Any, emoji: Any) -> None:
        """Experimental custom emoji deletion."""
        await self.request("DELETE", f"/api/v1/servers/{snowflake(server)}/emoji/{snowflake(emoji)}")

    async def create_scheduled_event(self, server: Any, event: Mapping[str, Any]) -> Any:
        """Experimental: event is a native Matador event object, not Discord's schema."""
        if not isinstance(event, Mapping) or not event:
            raise ValueError("Expected a nonempty native scheduled event object")
        return await self.request("POST", f"/api/v1/servers/{snowflake(server)}/events", json=serialize(event))

    async def edit_scheduled_event(self, server: Any, event_id: Any, event: Mapping[str, Any]) -> Any:
        """Experimental: replace the full native event object."""
        if not isinstance(event, Mapping) or not event:
            raise ValueError("Expected a nonempty native scheduled event object")
        return await self.request("PUT", f"/api/v1/servers/{snowflake(server)}/events/{snowflake(event_id)}",
                                  json=serialize(event))

    async def delete_scheduled_event(self, server: Any, event_id: Any) -> None:
        """Experimental native event cancellation."""
        await self.request("DELETE", f"/api/v1/servers/{snowflake(server)}/events/{snowflake(event_id)}")

    async def set_event_attendance(self, server: Any, event_id: Any, *, going: bool = True) -> None:
        """Experimental native event attendance."""
        if type(going) is not bool:
            raise TypeError("going must be bool")
        await self.request("PUT" if going else "DELETE",
                           f"/api/v1/servers/{snowflake(server)}/events/{snowflake(event_id)}/going")

    async def report_message(self, channel: Any, message: Any, reason: str) -> None:
        """Experimental: submit a native moderation report."""
        await self.request("POST", f"/api/v1/channels/{snowflake(channel)}/messages/{snowflake(message)}/report",
                           json={"reason": _name(reason)}, rate_retries=0)

    async def set_dm_recipient(self, dm: Any, user: Any, *, added: bool = True) -> None:
        """Experimental group-DM membership."""
        if type(added) is not bool:
            raise TypeError("added must be bool")
        await self.request("PUT" if added else "DELETE", f"/api/v1/dms/{snowflake(dm)}/users/{snowflake(user)}")

    async def leave_dm(self, dm: Any) -> None:
        """Leave a DM; does not delete other users' content."""
        await self.request("DELETE", f"/api/v1/dms/{snowflake(dm)}")

    async def move_voice_member(self, channel: Any, member: Any, destination: Any) -> None:
        """Experimental voice moderation; not a voice media connection."""
        cid, dest = snowflake(channel), snowflake(destination)
        if cid == dest:
            raise ValueError("Voice channels must differ")
        await self.request("PATCH", f"/api/v1/channels/{cid}/voice/{snowflake(member)}",
                           json={"channel_id": dest})

    async def set_voice_speaker(self, channel: Any, member: Any, *, speaker: bool) -> None:
        """Experimental stage speaker management."""
        if type(speaker) is not bool:
            raise TypeError("speaker must be bool")
        await self.request("PATCH", f"/api/v1/channels/{snowflake(channel)}/voice/{snowflake(member)}",
                           json={"speaker": speaker})

    async def disconnect_voice_member(self, channel: Any, member: Any) -> None:
        """Experimental voice participant disconnection."""
        await self.request("DELETE", f"/api/v1/channels/{snowflake(channel)}/voice/{snowflake(member)}")

    async def download_file(self, file_id: Any, name: str, *, max_bytes: int = 25_000_000) -> bytes:
        """Experimental bounded binary attachment download."""
        return await self.http.request_bytes(f"/api/v1/files/{snowflake(file_id)}/{segment(name)}", max_bytes=max_bytes)

    async def download_media(self, key: str, *, max_bytes: int = 25_000_000) -> bytes:
        """Experimental bounded binary media download."""
        return await self.http.request_bytes(f"/api/v1/media/{segment(key.removeprefix('u-'))}", max_bytes=max_bytes)

    async def reorder_channels(self, server: Any, placements: list[Mapping[str, Any]]) -> None:
        """Experimental: replace the entire channel order and parent relationships."""
        guild = snowflake(server)
        if not placements:
            raise ValueError("Supply the complete channel order")
        rows = []
        parents = {}
        for placement in placements:
            cid = snowflake(placement["id"])
            parent = placement.get("parent_id")
            parent = snowflake(parent) if parent is not None else None
            if cid in parents:
                raise ValueError("Duplicate channel")
            cached = self.get_channel(cid)
            if cached is not None and cached.server_id != guild:
                raise ValueError("Channel belongs to another server")
            parents[cid] = parent
            rows.append({"id": cid, "parent_id": parent})
        for cid in parents:
            visited = set()
            while cid is not None:
                if cid not in parents or cid in visited:
                    raise ValueError("Unknown parent or channel parent cycle")
                visited.add(cid)
                cid = parents[cid]
        await self.request("PUT", f"/api/v1/servers/{guild}/channels", json=rows)

    async def fetch_post(self, post: Any) -> Any:
        """Experimental native social feed post."""
        return await self.request("GET", f"/api/v1/posts/{snowflake(post)}")

    async def fetch_post_likes(self, post: Any) -> Any:
        """Experimental native post likes."""
        return await self.request("GET", f"/api/v1/posts/{snowflake(post)}/likes")

    async def upload_media(self, data: bytes, *, content_type: str) -> Any:
        """Experimental binary media upload; returns a native media key."""
        if not isinstance(data, bytes) or not 1 <= len(data) <= 25_000_000:
            raise ValueError("Expected 1 to 25000000 bytes")
        if content_type not in {"image/png", "image/jpeg", "image/gif", "image/webp"}:
            raise ValueError("Unsupported image MIME type")
        return await self.request("POST", "/api/v1/media", data=data,
                                  headers={"Content-Type": content_type}, rate_retries=0)

    async def fetch_bot_application(self) -> Any:
        return await self.request("GET", "/api/v1/bot")
