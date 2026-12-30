"""Matador permission flags and channel/category overwrites (experimental)."""
from dataclasses import dataclass
from enum import IntFlag
from typing import Any
from .utils import snowflake


def permission_mask(value: int | str) -> str:
    """Encode an unsigned 64-bit mask as a decimal string."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TypeError("Permission masks must be integers or decimal strings")
    if isinstance(value, str) and (not value.isascii() or not value.isdecimal()):
        raise ValueError("Expected an unsigned decimal permission mask")
    number = int(value)
    if not 0 <= number < 2**64:
        raise ValueError("Permission mask must be unsigned 64-bit")
    return str(number)


class Permissions(IntFlag):
    """Literal Matador bits, based on Torero 1.9.1 community contracts.

    Bit 12 is unknown. These flags do not resolve effective permissions,
    administrator bypass, role hierarchy, or inherited category permissions.
    """
    NONE = 0
    ADMINISTRATOR = 1 << 0
    MANAGE_SERVER = 1 << 1
    MANAGE_ROLES = 1 << 2
    MANAGE_CHANNELS = 1 << 3
    CREATE_INVITES = 1 << 4
    KICK_MEMBERS = 1 << 5
    BAN_MEMBERS = 1 << 6
    TIME_OUT_MEMBERS = 1 << 7
    VIEW_AUDIT_LOG = 1 << 8
    MANAGE_WEBHOOKS = 1 << 9
    VIEW_CHANNELS = 1 << 10
    SEND_MESSAGES = 1 << 11
    MANAGE_MESSAGES = 1 << 13
    EMBED_LINKS = 1 << 14
    ATTACH_FILES = 1 << 15
    READ_HISTORY = 1 << 16
    MENTION_EVERYONE = 1 << 17
    ADD_REACTIONS = 1 << 18
    USE_APP_COMMANDS = 1 << 19
    CONNECT = 1 << 20
    SPEAK = 1 << 21
    SHARE_SCREEN_AND_CAMERA = 1 << 22
    MUTE_MEMBERS = 1 << 23
    MOVE_MEMBERS = 1 << 24
    MANAGE_EVENTS = 1 << 25
    MANAGE_NICKNAMES = 1 << 26

    def __getattr__(self, name: str) -> bool:
        if name.startswith("_"):
            raise AttributeError(name)
        try:
            return self.contains(type(self).flag(name))
        except ValueError:
            raise AttributeError(name) from None

    @classmethod
    def flag(cls, name: str) -> "Permissions":
        try:
            if name.upper() == "NONE":
                raise KeyError(name)
            aliases = {"MANAGE_GUILD": "MANAGE_SERVER", "MODERATE_MEMBERS": "TIME_OUT_MEMBERS",
                       "VIEW_CHANNEL": "VIEW_CHANNELS", "READ_MESSAGE_HISTORY": "READ_HISTORY",
                       "CREATE_INSTANT_INVITE": "CREATE_INVITES", "USE_APPLICATION_COMMANDS": "USE_APP_COMMANDS"}
            return cls[aliases.get(name.upper(), name.upper())]
        except KeyError:
            raise ValueError(f"Unknown Matador permission: {name}") from None

    @classmethod
    def all(cls) -> "Permissions":
        return cls(sum(int(flag) for flag in cls))

    @classmethod
    def none(cls) -> "Permissions":
        return cls.NONE

    @classmethod
    def from_flags(cls, **flags: bool) -> "Permissions":
        return cls.NONE.with_flags(**flags)

    def with_flags(self, **flags: bool) -> "Permissions":
        """Return a modified mask, preserving unknown bits."""
        bits = int(self)
        for name, enabled in flags.items():
            if type(enabled) is not bool:
                raise TypeError("Role flags must be True or False")
            flag = int(self.flag(name))
            bits = bits | flag if enabled else bits & ~flag
        return type(self)(bits)

    def contains(self, required: int | str) -> bool:
        bits = int(permission_mask(required))
        return int(self) & bits == bits

    def to_dict(self) -> str:
        return permission_mask(self)


@dataclass(init=False)
class PermissionOverwrite:
    target: Any
    member: bool = False
    allow: int | str = 0
    deny: int | str = 0

    def __init__(self, target: Any = None, member: bool = False,
                 allow: int | str = 0, deny: int | str = 0, **flags: bool | None):
        self.target, self.member, self.allow, self.deny = target, member, allow, deny
        if flags:
            if allow or deny:
                raise ValueError("Use explicit masks or named flags, not both")
            resolved = type(self).from_flags(target, member=member, **flags)
            self.allow, self.deny = resolved.allow, resolved.deny

    def for_target(self, target: Any, *, member: bool = False) -> "PermissionOverwrite":
        if self.target is not None and snowflake(self.target) != snowflake(target):
            raise ValueError("Overwrite is bound to another target")
        return type(self)(target, member, self.allow, self.deny)

    @classmethod
    def from_flags(cls, target: Any, *, member: bool = False,
                   **flags: bool | None) -> "PermissionOverwrite":
        """True = allow, False = deny, None = neutral; all unspecified flags neutral."""
        allow, deny = 0, 0
        for name, enabled in flags.items():
            flag = int(Permissions.flag(name))
            if enabled is True:
                allow |= flag
            elif enabled is False:
                deny |= flag
            elif enabled is not None:
                raise TypeError("Overwrite flags must be True, False or None")
        return cls(target, member, allow, deny)

    def to_dict(self) -> dict[str, Any]:
        allow, deny = permission_mask(self.allow), permission_mask(self.deny)
        if int(allow) & int(deny):
            raise ValueError("Allow and deny masks must not overlap")
        if type(self.member) is not bool:
            raise TypeError("member must be a bool")
        return {"target": snowflake(self.target), "member": self.member,
                "allow": allow, "deny": deny}


@dataclass(frozen=True)
class MemberPermissions:
    """Verified server-role snapshot, not channel-effective access or an API ACL.

    `permissions` is the raw union of Everyone and assigned role masks. Use
    `has()` for the owner/Administrator override and re-fetch after awaits or
    before a sensitive write. A snapshot is not a permanent authorization.
    """

    server_id: str
    user_id: str
    owner_id: str
    role_ids: frozenset[str]
    permissions: Permissions
    top_role_position: int
    bot: bool

    @property
    def is_owner(self) -> bool:
        return self.user_id == self.owner_id

    @property
    def is_administrator(self) -> bool:
        return self.is_owner or self.permissions.contains(Permissions.ADMINISTRATOR)

    def has(self, required: int | str) -> bool:
        """Check a server-level bit mask, including owner/Administrator bypass.

        Unknown bits are never implicitly granted by the Administrator flag.
        Category/channel overrides, timeout and endpoint restrictions are not
        resolved by this method.
        """
        requested = int(permission_mask(required))
        known = 0
        for flag in Permissions:
            known |= int(flag)
        effective = int(self.permissions) | (known if self.is_administrator else 0)
        return effective & requested == requested

    def outranks(self, other: "MemberPermissions") -> bool:
        """Conservative rank comparison; not a grant of moderation permissions."""
        if (not isinstance(other, MemberPermissions) or self.server_id != other.server_id or
                self.owner_id != other.owner_id or self.user_id == other.user_id or other.is_owner):
            return False
        return self.is_owner or self.top_role_position > other.top_role_position
