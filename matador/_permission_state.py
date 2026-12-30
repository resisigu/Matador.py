"""Internal immutable gateway permission evidence; never trust public model.raw mutations."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .permissions import MemberPermissions, Permissions, permission_mask
from .utils import snowflake


@dataclass(frozen=True)
class ServerPermissionState:
    server_id: str
    owner_id: str
    roles: tuple[tuple[str, int, int], ...]
    channels: frozenset[str]

    @classmethod
    def from_server(cls, data: dict[str, Any]) -> ServerPermissionState:
        guild = snowflake(data["id"])
        owner = snowflake(data["owner_id"])
        if not isinstance(data["roles"], list) or not isinstance(data["channels"], list):
            raise ValueError("Incomplete server permission snapshot")
        roles = {}
        for row in data["roles"]:
            rid = snowflake(row["id"])
            position = row["position"]
            if rid in roles or type(position) is not int or position < 0:
                raise ValueError("Invalid role position or duplicate ID")
            if row.get("server_id") is not None and snowflake(row["server_id"]) != guild:
                raise ValueError("Role belongs to another server")
            roles[rid] = (int(permission_mask(row["permissions"])), position)
        if guild not in roles:
            raise ValueError("Missing Everyone role")
        channels = set()
        for row in data["channels"]:
            cid = snowflake(row["id"])
            if snowflake(row["server_id"]) != guild or cid in channels:
                raise ValueError("Invalid channel scope")
            channels.add(cid)
        return cls(guild, owner,
                   tuple((rid, bits, rank) for rid, (bits, rank) in roles.items()),
                   frozenset(channels))

    def with_channel(self, cid: str, present: bool) -> ServerPermissionState:
        return replace(self, channels=self.channels | {cid} if present else self.channels - {cid})

    def role_mask(self, role_id: str) -> int | None:
        return next((bits for rid, bits, _ in self.roles if rid == role_id), None)

    def resolve(self, member: Any, user_id: str) -> MemberPermissions:
        # The confirmed GET member route returns a nested user and role ID list.
        # Do not authorize using default/request-derived IDs, flattened records,
        # missing bot flags, or a role name/permission supplied by a member.
        user = member.raw["user"]
        if (not isinstance(user, dict) or snowflake(user["id"]) != user_id or
                member.id != user_id or member.server_id != self.server_id or
                type(user.get("bot")) is not bool):
            raise ValueError("Member identity not verified")
        assigned = member.raw["roles"]
        if not isinstance(assigned, list):
            raise ValueError("Missing assigned roles")
        ids = frozenset(snowflake(rid) for rid in assigned) | {self.server_id}
        table = {rid: (mask, rank) for rid, mask, rank in self.roles}
        bits, rank = 0, 0
        for rid in ids:
            role_mask, role_rank = table[rid]
            bits |= role_mask
            rank = max(rank, role_rank)
        return MemberPermissions(self.server_id, user_id, self.owner_id,
                                 ids, Permissions(bits), rank, user["bot"])
