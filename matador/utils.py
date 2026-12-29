"""Formatting and signature-independent helpers."""
from __future__ import annotations

from datetime import datetime
from typing import Any


def snowflake(value: Any) -> str:
    value = getattr(value, "id", value)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise TypeError("Matador IDs must be decimal strings or integers")
    value = str(value)
    if not value.isascii() or not value.isdecimal() or not 0 <= int(value) < 2**64:
        raise ValueError("Expected a decimal unsigned 64-bit Matador ID")
    return value


def mention(user: Any) -> str:
    return f"<@{snowflake(user)}>"


def role_mention(role: Any) -> str:
    return f"<@&{snowflake(role)}>"


def channel_mention(channel: Any) -> str:
    return f"<#{snowflake(channel)}>"


def timestamp(value: datetime | int, style: str = "f") -> str:
    if style not in ("t", "T", "d", "D", "f", "F", "R"):
        raise ValueError("Invalid timestamp style")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Use a timezone-aware datetime")
        value = int(value.timestamp())
    return f"<t:{int(value)}:{style}>"
