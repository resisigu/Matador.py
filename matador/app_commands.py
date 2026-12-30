"""Application-command helpers; attach commands via bot.tree.command()."""
from .ext.commands import (
    CommandTree, Option, check, guild_only, has_permissions, has_bot_permissions,
    has_guild_permissions, bot_has_guild_permissions, is_administrator, is_server_owner,
)

__all__ = ["CommandTree", "Option", "check", "guild_only", "has_permissions",
           "has_bot_permissions", "has_guild_permissions", "bot_has_guild_permissions",
           "is_administrator", "is_server_owner"]
