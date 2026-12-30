"""Unofficial asynchronous Python SDK for Matador.chat."""
from .client import Client
from .errors import (
    AuthenticationError, BadArgument, CheckFailure, CommandError, CommandNotFound,
    Forbidden, GatewayError, HTTPException, InteractionResponded, InvalidData,
    MatadorException, NotFound, RateLimited, ServerError, PermissionUnavailable,
)
from .models import Channel, ChannelKind, Interaction, Member, Message, Model, Role, Server, Thread, User
from .oauth import OAuthClient, pkce_pair
from .permissions import PermissionOverwrite, Permissions, MemberPermissions
from .ui import Button, Card, Embed, Choice, Form, FormField, Menu
from .webhook import Webhook, verify_signature
from . import utils

Guild = Server
ChannelType = ChannelKind

__version__ = "0.4.0"

__all__ = [
    "Client", "Channel", "ChannelKind", "Interaction", "Member", "Message", "Model", "Role", "Server",
    "Guild", "ChannelType", "Thread", "User", "Card", "Embed", "Button", "Choice", "Form", "FormField", "Menu", "PermissionOverwrite", "Permissions", "MemberPermissions",
    "Webhook", "verify_signature", "OAuthClient", "pkce_pair", "utils",
    "MatadorException", "HTTPException", "AuthenticationError", "Forbidden", "NotFound",
    "RateLimited", "ServerError", "GatewayError", "InvalidData", "InteractionResponded",
    "PermissionUnavailable", "CommandError", "CommandNotFound", "BadArgument", "CheckFailure", "__version__",
]
