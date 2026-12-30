"""Prefix and application command framework for Matador.py."""
from __future__ import annotations

import inspect
import importlib
from types import MappingProxyType
import shlex
from dataclasses import dataclass, field
from typing import Any, Callable, get_args, get_type_hints

from ...client import Client
from ...errors import BadArgument, CheckFailure, CommandError, HTTPException, PermissionUnavailable
from ...models import Channel, Interaction, Message, Role, User
from ...permissions import MemberPermissions, Permissions, permission_mask
from ...ui import present
from ...utils import snowflake

__all__ = ["Bot", "Context", "Command", "Option", "check",
           "CommandError", "BadArgument", "CheckFailure", "has_permissions",
           "has_bot_permissions", "is_administrator", "is_server_owner", "has_guild_permissions",
           "bot_has_guild_permissions", "guild_only", "Cog", "command"]


@dataclass
class Option:
    name: str
    about: str
    kind: str = "text"
    required: bool | None = None
    choices: list[str] | None = None
    suggest: bool | None = None

    def __post_init__(self) -> None:
        if self.kind not in ("text", "number", "flag", "person", "channel", "role"):
            raise ValueError(f"Unsupported option kind: {self.kind}")

    def to_dict(self) -> dict[str, Any]:
        return present(vars(self))


@dataclass
class Command:
    name: str
    callback: Callable[..., Any]
    about: str = ""
    kind: str = "chat"
    options: list[Option | dict[str, Any]] = field(default_factory=list)
    needs: Any = None

    def to_dict(self) -> dict[str, Any]:
        return present({"name": self.name, "about": self.about, "kind": self.kind,
                        "options": self.options or None, "needs": self.needs})


@dataclass
class Context:
    bot: Bot
    message: Message
    command: Command

    @property
    def author(self) -> User | None:
        return self.message.author

    @property
    def channel(self) -> Channel:
        return self.message.channel

    @property
    def server(self) -> Any:
        return self.message.server

    @property
    def guild(self) -> Any:
        return self.server

    async def fetch_permissions(self) -> MemberPermissions:
        return await self.message.fetch_author_permissions()

    async def send(self, content: str | None = None, **kwargs: Any) -> Message | None:
        return await self.channel.send(content, **kwargs)

    async def reply(self, content: str | None = None, **kwargs: Any) -> Message | None:
        return await self.message.reply(content, **kwargs)


def check(predicate: Callable[..., Any]) -> Callable[..., Any]:
    """Attach a synchronous or asynchronous predicate to a command callback."""
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        checks = list(getattr(func, "__matador_checks__", []))
        checks.append(predicate)
        func.__matador_checks__ = checks
        return func
    return decorator


def _required_mask(masks, flags) -> Permissions:
    bits = 0
    for value in masks:
        bits |= int(permission_mask(value))
    for name, enabled in flags.items():
        if enabled is not True:
            raise ValueError("Permission checks require True flags")
        bits |= int(Permissions.flag(name))
    if not bits:
        raise ValueError("At least one permission is required")
    return Permissions(bits)


async def _actor_permissions(ctx: Context | Interaction) -> MemberPermissions:
    try:
        result = await ctx.fetch_permissions()
    except (PermissionUnavailable, KeyError, TypeError, ValueError):
        raise CheckFailure("Current member permissions could not be verified") from None
    if result.bot:
        raise CheckFailure("This command requires a human server member")
    return result


def has_permissions(*masks: int | str, **flags: bool) -> Callable[..., Any]:
    """Require all specified SERVER permissions; works for prefix/slash/components.

    Example: @commands.has_permissions(manage_server=True).
    Not a channel-effective permission check. Missing evidence denies access.
    """
    required = _required_mask(masks, flags)
    async def predicate(ctx: Context | Interaction) -> bool:
        return (await _actor_permissions(ctx)).has(required)
    return check(predicate)


has_guild_permissions = has_permissions


def is_administrator() -> Callable[..., Any]:
    return has_permissions(Permissions.ADMINISTRATOR)


def is_server_owner() -> Callable[..., Any]:
    async def predicate(ctx: Context | Interaction) -> bool:
        return (await _actor_permissions(ctx)).is_owner
    return check(predicate)


def has_bot_permissions(*masks: int | str, **flags: bool) -> Callable[..., Any]:
    """Require the Bot's own server-level permissions, not the invoking user's."""
    required = _required_mask(masks, flags)
    async def predicate(ctx: Context | Interaction) -> bool:
        try:
            if isinstance(ctx, Context):
                client, cid, guild = ctx.bot, ctx.message.channel_id, ctx.message.raw.get("server_id")
            else:
                client, cid, guild = ctx._client, ctx.channel_id, ctx.server_id
            if client.user is None or cid is None:
                raise PermissionUnavailable("Bot identity unavailable")
            result = await client.fetch_actor_permissions(cid, client.user.id, server=guild)
            return result.bot and result.has(required)
        except (PermissionUnavailable, KeyError, TypeError, ValueError):
            raise CheckFailure("Current bot permissions could not be verified") from None
    return check(predicate)


bot_has_guild_permissions = has_bot_permissions


def guild_only() -> Callable[..., Any]:
    async def predicate(ctx: Context | Interaction) -> bool:
        if isinstance(ctx, Context):
            return ctx.bot.get_server_for_channel(ctx.message.channel_id, server=ctx.message.raw.get("server_id")) is not None
        return ctx.guild is not None
    return check(predicate)


def command(name: str | None = None, *, aliases: list[str] | None = None) -> Callable[..., Any]:
    """Declare a command for a Cog or Bot.add_command (no network side effect)."""
    def decorator(func):
        func.__matador_command__ = (name, tuple(aliases or ()))
        return func
    return decorator


class Cog:
    """Organize command callbacks and listeners as ordinary Python methods."""
    @classmethod
    def listener(cls, name: str | None = None) -> Callable[..., Any]:
        def decorate(func):
            func.__matador_listener__ = name or func.__name__
            return func
        return decorate

    @property
    def qualified_name(self) -> str:
        return type(self).__name__

    async def cog_load(self) -> None:
        pass

    async def cog_unload(self) -> None:
        pass


class CommandTree:
    """Small discord.py-style facade over Matador application command registration."""
    def __init__(self, bot: Bot):
        self.bot = bot

    def command(self, *, name: str | None = None, description: str | None = None, **kwargs):
        return self.bot.application_command(name, about=description, **kwargs)

    def get_commands(self) -> list[Command]:
        return list(self.bot.application_commands.values())

    async def sync(self, *, guild: Any = None) -> Any:
        return await self.bot.sync_commands(server_id=guild)


async def _checks(callback: Callable[..., Any], ctx: Any) -> None:
    for predicate in getattr(callback, "__matador_checks__", []):
        result = predicate(ctx)
        if inspect.isawaitable(result):
            result = await result
        if not result:
            raise CheckFailure("You cannot use this command")


def _parameters(func: Callable[..., Any]) -> list[tuple[inspect.Parameter, Any]]:
    parameters = list(inspect.signature(func).parameters.values())
    if not parameters or parameters[0].kind not in (
            inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
        raise TypeError("The first command argument must be a context/interaction")
    hints = get_type_hints(func)
    return [(p, hints.get(p.name, p.annotation)) for p in parameters[1:]]


def _unwrap(annotation: Any) -> Any:
    if type(None) in get_args(annotation):
        non_null = [t for t in get_args(annotation) if t is not type(None)]
        if len(non_null) == 1:
            return non_null[0]
    return annotation


def _kind(annotation: Any) -> str:
    annotation = _unwrap(annotation)
    if annotation in (str, Any, inspect.Parameter.empty):
        return "text"
    if annotation in (int, float):
        return "number"
    if annotation is bool:
        return "flag"
    if annotation is User:
        return "person"
    if annotation is Channel:
        return "channel"
    if annotation is Role:
        return "role"
    raise TypeError(f"Unsupported option annotation: {annotation}; provide explicit options")


def _convert(value: Any, annotation: Any, ctx: Any) -> Any:
    annotation = _unwrap(annotation)
    try:
        if annotation in (inspect.Parameter.empty, Any):
            return value
        if annotation is str:
            return str(value)
        if annotation is bool:
            if isinstance(value, bool):
                return value
            word = str(value).lower()
            if word in ("true", "yes", "1", "on"):
                return True
            if word in ("false", "no", "0", "off"):
                return False
            raise ValueError("expected true/false")
        if annotation is int:
            if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
                raise ValueError("expected an integer")
            return int(value)
        if annotation is float:
            if isinstance(value, bool):
                raise ValueError("expected a number")
            return float(value)
        if annotation in (User, Role, Channel):
            client = ctx.bot if isinstance(ctx, Context) else ctx._client
            if isinstance(value, dict):
                return annotation(client, value)
            if isinstance(value, str):
                for prefix in ("<@&", "<@", "<#"):
                    if value.startswith(prefix) and value.endswith(">"):
                        value = value[len(prefix):-1]
                        break
            id_ = snowflake(value)
            if annotation is Channel:
                return client.get_channel(id_) or Channel(client, {"id": id_})
            return annotation(client, {"id": id_})
        # Explicit schemas can opt out of automatic conversion with Any.
        raise TypeError("unsupported converter")
    except (ValueError, TypeError, OverflowError) as exc:
        raise BadArgument("Invalid command argument") from exc


class Bot(Client):
    """Client with text commands and Matador application commands.

    Slash commands are replaced in bulk at startup. Configure command_server
    for a safe development deployment. Set auto_sync=False for multi-process shards.
    """

    def __init__(self, command_prefix: str = "!", *, auto_sync: bool = True,
                 command_server: Any = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        if not isinstance(command_prefix, str) or not command_prefix:
            raise ValueError("command_prefix must be a nonempty string")
        self.command_prefix = command_prefix
        self.auto_sync = auto_sync
        self.command_server = command_server
        self.commands: dict[str, Command] = {}
        self.application_commands: dict[tuple[str, str], Command] = {}
        self._components: dict[tuple[str, str], Callable[..., Any]] = {}
        self.tree = CommandTree(self)
        self._cogs = {}
        self._cog_bindings = {}
        self._extensions = {}
        self.add_listener(self.process_commands, "message")
        self.add_listener(self.process_interaction, "interaction")

    def get_command(self, name: str) -> Command | None:
        return self.commands.get(name)

    def add_command(self, callback: Callable[..., Any]) -> Command:
        name, aliases = getattr(callback, "__matador_command__", (None, ()))
        self.command(name, aliases=list(aliases))(callback)
        return self.commands[name or callback.__name__]

    def remove_command(self, name: str) -> Command | None:
        cmd = self.commands.get(name)
        if cmd is not None:
            if name == cmd.name:
                for alias in [key for key, value in self.commands.items() if value is cmd]:
                    self.commands.pop(alias)
            else:
                self.commands.pop(name)
        return cmd

    @property
    def cogs(self):
        return MappingProxyType(self._cogs)

    @property
    def extensions(self):
        return MappingProxyType({name: value[0] for name, value in self._extensions.items()})

    def get_cog(self, name: str) -> Cog | None:
        return self._cogs.get(name)

    async def add_cog(self, cog: Cog) -> None:
        if not isinstance(cog, Cog) or cog.qualified_name in self._cogs:
            raise ValueError("Invalid or duplicate cog")
        registered, listeners = [], []
        try:
            for name in dir(type(cog)):
                definition = getattr(type(cog), name)
                if hasattr(definition, "__matador_command__"):
                    registered.append(self.add_command(getattr(cog, name)))
                if hasattr(definition, "__matador_listener__"):
                    event = definition.__matador_listener__
                    callback = getattr(cog, name)
                    self.add_listener(callback, event)
                    listeners.append((event, callback))
            await cog.cog_load()
        except BaseException:
            for cmd in registered:
                self.remove_command(cmd.name)
            for event, callback in listeners:
                self.remove_listener(callback, event)
            raise
        self._cogs[cog.qualified_name] = cog
        self._cog_bindings[cog.qualified_name] = registered, listeners

    async def remove_cog(self, name: str) -> Cog | None:
        cog = self._cogs.pop(name, None)
        if cog is not None:
            registered, listeners = self._cog_bindings.pop(name)
            for cmd in registered:
                if self.commands.get(cmd.name) is cmd:
                    self.remove_command(cmd.name)
            for event, callback in listeners:
                self.remove_listener(callback, event)
            await cog.cog_unload()
        return cog

    async def load_extension(self, name: str) -> None:
        """Load a trusted local Python module exposing async setup(bot)."""
        if name in self._extensions:
            raise ValueError("Extension already loaded")
        module = importlib.import_module(name)
        setup = getattr(module, "setup", None)
        if not inspect.iscoroutinefunction(setup):
            raise TypeError("Extension must define async setup(bot)")
        old_commands, old_apps, old_components = dict(self.commands), dict(self.application_commands), dict(self._components)
        old_listeners = {key: list(value) for key, value in self._listeners.items()}
        old_cogs = set(self._cogs)
        try:
            await setup(self)
        except BaseException:
            for cog in set(self._cogs) - old_cogs:
                await self.remove_cog(cog)
            self.commands.clear(); self.commands.update(old_commands)
            self.application_commands.clear(); self.application_commands.update(old_apps)
            self._components.clear(); self._components.update(old_components)
            self._listeners.clear(); self._listeners.update(old_listeners)
            raise
        self._extensions[name] = (module, set(self._cogs) - old_cogs,
             {k: v for k, v in self.commands.items() if k not in old_commands},
             {k: v for k, v in self.application_commands.items() if k not in old_apps},
             {k: v for k, v in self._components.items() if k not in old_components},
             [(k, v) for k, values in self._listeners.items() for v in values if v not in old_listeners.get(k, [])])

    async def unload_extension(self, name: str) -> None:
        module, cogs, cmds, apps, components, listeners = self._extensions.pop(name)
        for cog in cogs:
            await self.remove_cog(cog)
        for table, entries in ((self.commands, cmds), (self.application_commands, apps), (self._components, components)):
            for key, value in entries.items():
                if table.get(key) is value:
                    table.pop(key)
        for event, callback in listeners:
            self.remove_listener(callback, event)
        teardown = getattr(module, "teardown", None)
        if teardown is not None:
            await teardown(self)

    @staticmethod
    def _validate_callback(func: Callable[..., Any]) -> None:
        if not inspect.iscoroutinefunction(func):
            raise TypeError("Commands and interaction callbacks must be async functions")

    def command(self, name: str | None = None, *, aliases: list[str] | None = None) -> Callable[..., Any]:
        """Register a prefix command. Quoted words and keyword-only trailing text are supported."""
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self._validate_callback(func)
            names = [name or func.__name__, *(aliases or [])]
            if any(not n or any(c.isspace() for c in n) for n in names):
                raise ValueError("Invalid command name")
            if len(set(names)) != len(names) or any(n in self.commands for n in names):
                raise ValueError("Duplicate command name or alias")
            _parameters(func)
            cmd = Command(names[0], func, inspect.getdoc(func) or "")
            for n in names:
                self.commands[n] = cmd
            return func
        return decorator

    def application_command(self, name: str | None = None, *, about: str | None = None,
                            kind: str = "chat", options: list[Option | dict[str, Any]] | None = None,
                            needs: Any = None) -> Callable[..., Any]:
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self._validate_callback(func)
            if kind not in ("chat", "message", "person"):
                raise ValueError("Unsupported command kind")
            actual = name or func.__name__
            if not actual or (kind == "chat" and any(c.isspace() for c in actual)):
                raise ValueError("Invalid application command name")
            key = (kind, actual)
            if key in self.application_commands:
                raise ValueError(f"Duplicate application command: {actual}")
            parameters = _parameters(func)
            for p, _ in parameters:
                if p.kind not in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY):
                    raise TypeError("Application command options must be named parameters")
            schema = options
            if schema is None:
                schema = [Option(p.name, p.name.replace("_", " "), _kind(annotation),
                                 required=p.default is p.empty)
                          for p, annotation in parameters] if kind == "chat" else []
            self.application_commands[key] = Command(
                actual, func, about or (inspect.getdoc(func) or actual).splitlines()[0],
                kind, list(schema), needs
            )
            return func
        return decorator

    slash_command = application_command

    def _component(self, kind: str, name: str) -> Callable[..., Any]:
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self._validate_callback(func)
            key = (kind, name)
            if key in self._components:
                raise ValueError(f"Duplicate {kind} handler: {name}")
            self._components[key] = func
            return func
        return decorator

    def button(self, id: str) -> Callable[..., Any]:
        return self._component("button", id)

    def menu(self, id: str) -> Callable[..., Any]:
        return self._component("menu", id)

    def form(self, id: str) -> Callable[..., Any]:
        return self._component("form", id)

    def autocomplete(self, name: str) -> Callable[..., Any]:
        return self._component("suggest", name)

    async def sync_commands(self, *, server_id: Any = None) -> Any:
        """Replace all commands in the chosen scope (even if none remain)."""
        return await self.replace_commands(list(self.application_commands.values()),
                                           server_id=server_id if server_id is not None else self.command_server)

    async def setup_hook(self) -> None:
        # Avoid wiping existing remote commands if no slash commands are declared.
        if self.auto_sync and self.application_commands and self.shard_id == 0:
            await self.sync_commands()

    async def process_commands(self, message: Message) -> None:
        if not message.content.startswith(self.command_prefix):
            self._debug("prefix ignored: no matching prefix or message text unavailable")
            return
        text = message.content[len(self.command_prefix):].lstrip()
        if not text:
            return
        # Allow any whitespace, including tabs/newlines.
        parts = text.split(maxsplit=1)
        name, arguments = parts[0], parts[1] if len(parts) == 2 else ""
        command = self.commands.get(name)
        if command is None:
            self._debug("prefix ignored: no registered command")
            return
        author = message.author
        if author is None:
            # Some message events omit author details. Resolve only a known
            # matching command via the documented single-message endpoint.
            # Do not fetch redacted text to circumvent Message content settings.
            self._debug("prefix: missing author; looking up message")
            try:
                fetched = await self.fetch_message(message.channel_id, message.id)
            except Exception as exc:
                await self.on_error("prefix_author_lookup", exc)
                return
            author = fetched.author
            if author is not None:
                message = Message(self, {**fetched.raw, **message.raw, "author": author.raw})
        if author is None:
            self._debug("prefix ignored: author identity unavailable after lookup")
            return
        if author.bot or (self.user is not None and author.id == self.user.id):
            self._debug("prefix ignored: bot or self message")
            return
        ctx = Context(self, message, command)
        self._debug(f"prefix dispatch: {command.name}")
        try:
            await _checks(command.callback, ctx)
            try:
                tokens = shlex.split(arguments)
            except ValueError as exc:
                raise BadArgument("Unclosed quote") from exc
            args, kwargs = [], {}
            for p, annotation in _parameters(command.callback):
                if p.kind == p.VAR_POSITIONAL:
                    args.extend(_convert(v, annotation, ctx) for v in tokens)
                    tokens.clear()
                elif p.kind == p.VAR_KEYWORD:
                    raise BadArgument("Arbitrary keyword arguments are unsupported")
                elif p.kind == p.KEYWORD_ONLY:
                    if tokens:
                        kwargs[p.name] = _convert(" ".join(tokens), annotation, ctx)
                        tokens.clear()
                    elif p.default is p.empty:
                        raise BadArgument(f"Missing argument: {p.name}")
                elif tokens:
                    args.append(_convert(tokens.pop(0), annotation, ctx))
                elif p.default is p.empty:
                    raise BadArgument(f"Missing argument: {p.name}")
                else:
                    args.append(p.default)
            if tokens:
                raise BadArgument("Too many arguments")
            await command.callback(ctx, *args, **kwargs)
            self._debug(f"prefix completed: {command.name}")
        except Exception as exc:
            detail = f"HTTP {exc.status}" if isinstance(exc, HTTPException) else type(exc).__name__
            self._debug(f"prefix failed: {detail}")
            self.dispatch("command_error", ctx, exc)

    async def on_command_error(self, ctx: Context, error: Exception) -> None:
        if isinstance(error, CommandError):
            await ctx.reply(str(error))
        else:
            await self.on_error("command", error)

    async def process_interaction(self, interaction: Interaction) -> None:
        try:
            if interaction.kind in ("button", "menu", "form", "suggest"):
                callback = self._components.get((interaction.kind, interaction.name))
                if callback is not None:
                    await _checks(callback, interaction)
                    await callback(interaction)
                return
            command = self.application_commands.get((interaction.kind, interaction.name))
            # The public docs don't enumerate incoming command kinds. Fall back to an
            # unambiguous registered command name, never to a component.
            if command is None:
                matches = [v for (_, name), v in self.application_commands.items()
                           if name == interaction.name]
                command = matches[0] if len(matches) == 1 else None
            if command is None:
                return
            await _checks(command.callback, interaction)
            options = interaction.options
            kwargs = {}
            for p, annotation in _parameters(command.callback):
                if p.name in options:
                    kwargs[p.name] = _convert(options[p.name], annotation, interaction)
                elif p.default is p.empty:
                    raise BadArgument(f"Missing argument: {p.name}")
            await command.callback(interaction, **kwargs)
        except Exception as exc:
            self.dispatch("interaction_error", interaction, exc)

    async def on_interaction_error(self, interaction: Interaction, error: Exception) -> None:
        if not interaction.responded:
            text = str(error) if isinstance(error, CommandError) else "An error occurred."
            if interaction.kind == "suggest":
                await interaction.suggest([])
            else:
                await interaction.respond(text, private=True)
        if not isinstance(error, CommandError):
            await self.on_error("interaction", error)
