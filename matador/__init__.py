"""Unofficial asynchronous Python SDK for Matador.chat."""
from .client import Client
from .errors import (
    AuthenticationError, BadArgument, CheckFailure, CommandError, CommandNotFound,
    Forbidden, GatewayError, HTTPException, InteractionResponded, InvalidData,
    MatadorException, NotFound, RateLimited, ServerError, PermissionUnavailable,
)
from .models import Channel, ChannelKind, Interaction, Member, Message, Model, Role, Server, User
from .oauth import OAuthClient, pkce_pair
from .permissions import PermissionOverwrite, Permissions, MemberPermissions
from .ui import Button, Card, Choice, Form, FormField, Menu
from .webhook import Webhook, verify_signature
from . import utils

__version__ = "0.3.1"

__all__ = [
    "Client", "Channel", "ChannelKind", "Interaction", "Member", "Message", "Model", "Role", "Server",
    "User", "Card", "Button", "Choice", "Form", "FormField", "Menu", "PermissionOverwrite", "Permissions", "MemberPermissions",
    "Webhook", "verify_signature", "OAuthClient", "pkce_pair", "utils",
    "MatadorException", "HTTPException", "AuthenticationError", "Forbidden", "NotFound",
    "RateLimited", "ServerError", "GatewayError", "InvalidData", "InteractionResponded",
    "PermissionUnavailable", "CommandError", "CommandNotFound", "BadArgument", "CheckFailure", "__version__",
]
