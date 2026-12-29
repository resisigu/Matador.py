"""Permission overwrites use numeric masks defined by the server, not Discord's flags."""
from dataclasses import dataclass
from typing import Any
from .utils import snowflake


@dataclass
class PermissionOverwrite:
    target: Any
    member: bool = False
    allow: int | str = 0
    deny: int | str = 0

    def to_dict(self) -> dict[str, Any]:
        allow, deny = int(self.allow), int(self.deny)
        if allow < 0 or deny < 0 or allow & deny:
            raise ValueError("Masks must be nonnegative and must not overlap")
        return {"target": snowflake(self.target), "member": self.member,
                "allow": str(allow), "deny": str(deny)}
