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
    roles_valid: bool = True
    overwrites: tuple[tuple[str, tuple[tuple[str, bool, int, int], ...] | None], ...] = ()

    @classmethod
    def from_server(cls, data: dict[str, Any]) -> ServerPermissionState:
        guild = snowflake(data["id"])
        owner = snowflake(data["owner_id"])
        if not isinstance(data["channels"], list):
            raise ValueError("Incomplete channel scope")
        roles = {}
        roles_valid = True
        try:
            if not isinstance(data["roles"], list):
                raise ValueError("Incomplete server roles")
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
        except (AttributeError, KeyError, TypeError, ValueError):
            roles_valid = False
            roles.clear()
        channels = set()
        overwrites = []
        for row in data["channels"]:
            cid = snowflake(row["id"])
            if snowflake(row["server_id"]) != guild or cid in channels:
                raise ValueError("Invalid channel scope")
            channels.add(cid)
            overwrites.append((cid, cls.parse_overwrites(row)))
        return cls(guild, owner,
                   tuple((rid, bits, rank) for rid, (bits, rank) in roles.items()),
                   frozenset(channels), roles_valid, tuple(overwrites))

    @staticmethod
    def parse_overwrites(row: dict[str, Any]) -> tuple[tuple[str, bool, int, int], ...] | None:
        try:
            result = []
            if not isinstance(row["overwrites"], list):
                return None
            for entry in row["overwrites"]:
                target = snowflake(entry["target"])
                member = entry["member"]
                allow, deny = int(permission_mask(entry["allow"])), int(permission_mask(entry["deny"]))
                if type(member) is not bool or allow & deny:
                    return None
                result.append((target, member, allow, deny))
            return tuple(result)
        except (KeyError, TypeError, ValueError):
            return None

    def with_channel(self, cid: str, present: bool, row: dict[str, Any] | None = None) -> ServerPermissionState:
        rules = dict(self.overwrites)
        if present:
            rules[cid] = self.parse_overwrites(row or {})
        else:
            rules.pop(cid, None)
        return replace(self, channels=self.channels | {cid} if present else self.channels - {cid},
                       overwrites=tuple(rules.items()))

    def safe_self_role(self, rid: str) -> bool:
        if not self.roles_valid or rid == self.server_id or self.role_mask(rid) != 0:
            return False
        if set(dict(self.overwrites)) != self.channels:
            return False
        return all(rules is not None and not any(target == rid and not member and allow
                      for target, member, allow, _ in rules) for _, rules in self.overwrites)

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
        # Ownership is a separately authenticated gateway fact. A missing
        # role table cannot revoke the owner, but must never grant a non-owner.
        if user_id == self.owner_id and not self.roles_valid:
            return MemberPermissions(self.server_id, user_id, self.owner_id,
                                     frozenset(), Permissions.NONE, 0, user["bot"])
        if not self.roles_valid:
            raise ValueError("Current role table unavailable")
        assigned = member.raw.get("roles")
        if user_id == self.owner_id and (not isinstance(assigned, list) or
                any(str(rid) not in {r[0] for r in self.roles} for rid in assigned)):
            return MemberPermissions(self.server_id, user_id, self.owner_id,
                                     frozenset(), Permissions.NONE, 0, user["bot"])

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
