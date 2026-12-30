"""A practical Matador.py bot example using normal application commands.

Run with MATADOR_TOKEN in the environment. Management commands are disabled
unless an administrator account and its server have been explicitly configured.
This example never modifies resources automatically on startup.
"""

import logging
import os

import matador
from matador.ext import commands


# Configuration: keep the Bot token outside source control.
TOKEN = os.getenv("MATADOR_TOKEN", "")
PREFIX = os.getenv("MATADOR_PREFIX", "!")
APP_ID = os.getenv("MATADOR_APP_ID") or None
COMMAND_SERVER = os.getenv("MATADOR_COMMAND_SERVER") or None
SYNC_COMMANDS = os.getenv("MATADOR_SYNC_COMMANDS") == "1"
SYNC_GLOBAL = os.getenv("MATADOR_SYNC_GLOBAL") == "1"
ADMIN_SERVER = os.getenv("MATADOR_ADMIN_SERVER") or None


def configured_ids(variable: str) -> set[str]:
    """Comma-separated, validated Matador user or role IDs."""
    return {
        matador.utils.snowflake(value.strip())
        for value in os.getenv(variable, "").split(",") if value.strip()
    }


ADMIN_IDS = configured_ids("MATADOR_ADMIN_IDS")
ASSIGNABLE_ROLES = configured_ids("MATADOR_ASSIGNABLE_ROLE_IDS")

if COMMAND_SERVER:
    COMMAND_SERVER = matador.utils.snowflake(COMMAND_SERVER)
if ADMIN_SERVER:
    ADMIN_SERVER = matador.utils.snowflake(ADMIN_SERVER)
if SYNC_COMMANDS and not COMMAND_SERVER and not SYNC_GLOBAL:
    raise ValueError("Set MATADOR_COMMAND_SERVER or explicitly enable MATADOR_SYNC_GLOBAL=1")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example_bot")

bot = commands.Bot(
    command_prefix=PREFIX,
    app_id=APP_ID,
    command_server=COMMAND_SERVER,
    auto_sync=SYNC_COMMANDS,
)


# ===== Events and error handling =====

@bot.event
async def on_ready():
    logger.info("Connected as %s; servers=%d; SDK=%s",
                bot.user.id if bot.user else "unknown", len(bot.servers), matador.__version__)


def error_text(error: Exception) -> str:
    if isinstance(error, commands.CheckFailure):
        return "You do not have permission to use this command."
    if isinstance(error, commands.BadArgument):
        return "Invalid arguments. Check the command usage."
    if isinstance(error, matador.HTTPException):
        if error.status == 403:
            return "The bot does not have the required permissions for this operation."
        if error.status == 404:
            return "The requested member or resource was not found."
        if error.status == 429:
            return "Too many requests. Please try again later."
    if isinstance(error, ValueError):
        return "Invalid input or configuration."
    return "The operation failed. Please try again later."


def log_error(event: str, error: Exception) -> None:
    # Avoid logging raw responses, credentials or interaction tokens.
    detail = f"HTTP {error.status}" if isinstance(error, matador.HTTPException) else type(error).__name__
    logger.warning("%s: %s", event, detail)


@bot.event
async def on_command_error(ctx: commands.Context, error: Exception):
    log_error("command", error)
    await ctx.reply(error_text(error))


@bot.event
async def on_interaction_error(interaction: matador.Interaction, error: Exception):
    log_error("interaction", error)
    if not interaction.responded:
        await interaction.reply(error_text(error), private=True)


@bot.event
async def on_error(event: str, error: Exception):
    log_error(event, error)


# ===== Public commands =====

def help_card(include_admin: bool = False) -> matador.Card:
    card = matador.Card(
        title="Bot commands",
        text=f"Prefix: {PREFIX}  |  Slash commands: /ping, /help, /about, /tools",
        color="#3978e8",
    ).add_field(name="Utilities", value=f"{PREFIX}ping, {PREFIX}help, {PREFIX}serverinfo")
    if include_admin:
        card.add_field(
            name="Moderation",
            value=(f"{PREFIX}kick <user> · {PREFIX}ban <user> · {PREFIX}unban <user>\n"
                   f"{PREFIX}timeout <user> <minutes> · {PREFIX}untimeout <user>\n"
                   f"{PREFIX}nick <user> <name> · {PREFIX}resetnick <user>\n"
                   f"{PREFIX}memberinfo <user>"),
        )
        card.add_field(
            name="Server management",
            value=(f"{PREFIX}category <name> · {PREFIX}textchannel <name> [category ID]\n"
                   f"{PREFIX}voicechannel <name> [category ID] · {PREFIX}role <name>\n"
                   f"{PREFIX}addrole <user> <role> · {PREFIX}removerole <user> <role>"),
        )
    return card


def is_admin(ctx: commands.Context) -> bool:
    # Explicit application-level authorization, not an inferred server role.
    # Matador additionally enforces the bot's own permissions and hierarchy.
    return bool(
        ADMIN_SERVER and ctx.server is not None and ctx.server.id == ADMIN_SERVER
        and ctx.author is not None and not ctx.author.bot and ctx.author.id in ADMIN_IDS
    )


@bot.command()
async def ping(ctx: commands.Context):
    await ctx.reply("Pong!")


@bot.command()
async def help(ctx: commands.Context):
    await ctx.reply(card=help_card(is_admin(ctx)))


@bot.command()
async def serverinfo(ctx: commands.Context):
    server = ctx.server
    if server is None:
        await ctx.reply("Use this command inside a server.")
        return
    card = matador.Card(title=server.name, color="#3978e8")
    card.add_field(name="Server ID", value=server.id)
    card.add_field(name="Cached channels", value=str(len(server.channels)))
    card.add_field(name="Cached categories", value=str(len(server.categories)))
    await ctx.reply(card=card)


@bot.slash_command(name="ping", about="Check whether the bot is online")
async def slash_ping(interaction: matador.Interaction):
    await interaction.reply("Pong!", private=True)


@bot.slash_command(name="help", about="View available commands")
async def slash_help(interaction: matador.Interaction):
    await interaction.reply(card=help_card(), private=True)


@bot.slash_command(about="About this bot")
async def about(interaction: matador.Interaction):
    await interaction.reply(
        card=matador.Card(title="About", text=f"Powered by Matador.py {matador.__version__}"),
        private=True,
    )


# ===== Buttons, menus and forms =====

@bot.slash_command(about="Open the utility menu")
async def tools(interaction: matador.Interaction):
    await interaction.reply(
        card=matador.Card(title="Utilities", text="Choose a tool."),
        buttons=[matador.Button("Text length", id="utility:length", main=True)],
        menus=[
            matador.Menu(id="utility:menu", hint="Select an option")
            .add_choice(value="help", label="Command guide")
            .add_choice(value="about", label="About this bot")
        ],
        private=True,
    )


@bot.button("utility:length")
async def text_length(interaction: matador.Interaction):
    form = matador.Form("utility:length-form", "Text length")
    form.add_field(id="text", label="Enter text", long=True)
    await interaction.show_form(form)


@bot.form("utility:length-form")
async def length_result(interaction: matador.Interaction):
    text = interaction.options.get("text")
    if not isinstance(text, str):
        await interaction.reply("No text provided.", private=True)
        return
    await interaction.reply(f"Characters: {len(text)} | Words: {len(text.split())}", private=True)


@bot.menu("utility:menu")
async def utility_menu(interaction: matador.Interaction):
    if interaction.values == ["help"]:
        await interaction.reply(card=help_card(), private=True)
    elif interaction.values == ["about"]:
        await interaction.reply(f"Matador.py {matador.__version__}", private=True)
    else:
        await interaction.reply("Unknown option.", private=True)


# ===== Moderation commands =====

def management_server(ctx: commands.Context) -> matador.Server:
    if not is_admin(ctx):
        raise commands.CheckFailure("Management commands are restricted")
    return ctx.server


def management_target(ctx: commands.Context, person: matador.User) -> str:
    if ctx.author is not None and person.id == ctx.author.id:
        raise commands.BadArgument("Cannot target yourself")
    if bot.user is not None and person.id == bot.user.id:
        raise commands.BadArgument("Cannot target this bot")
    if person.id in ADMIN_IDS:
        raise commands.BadArgument("Cannot target a configured administrator")
    return person.id


@bot.command()
@commands.check(is_admin)
async def memberinfo(ctx: commands.Context, person: matador.User):
    member = await management_server(ctx).fetch_member(person)
    card = matador.Card(title="Member information", color="#3978e8")
    card.add_field(name="User ID", value=member.id)
    card.add_field(name="Username", value=member.name or "Unknown")
    card.add_field(name="Nickname", value=member.nick or "(none)")
    card.add_field(name="Timeout", value=(matador.utils.timestamp(member.timeout_until)
                                        if member.timeout_until else "(none)"))
    await ctx.reply(card=card)


@bot.command()
@commands.check(is_admin)
async def kick(ctx: commands.Context, person: matador.User):
    await management_server(ctx).kick(management_target(ctx, person))
    await ctx.reply(f"Kicked user {person.id}.")


@bot.command()
@commands.check(is_admin)
async def ban(ctx: commands.Context, person: matador.User):
    await management_server(ctx).ban(management_target(ctx, person))
    await ctx.reply(f"Banned user {person.id}.")


@bot.command()
@commands.check(is_admin)
async def unban(ctx: commands.Context, person: matador.User):
    await management_server(ctx).unban(person.id)
    await ctx.reply(f"Unbanned user {person.id}.")


@bot.command()
@commands.check(is_admin)
async def timeout(ctx: commands.Context, person: matador.User, minutes: int):
    if not 1 <= minutes <= 40320:
        raise commands.BadArgument("Timeout must be between 1 and 40320 minutes")
    await management_server(ctx).timeout(management_target(ctx, person), minutes)
    await ctx.reply(f"Timed out user {person.id} for {minutes} minute(s).")


@bot.command()
@commands.check(is_admin)
async def untimeout(ctx: commands.Context, person: matador.User):
    await management_server(ctx).clear_timeout(management_target(ctx, person))
    await ctx.reply(f"Removed timeout from user {person.id}.")


@bot.command()
@commands.check(is_admin)
async def nick(ctx: commands.Context, person: matador.User, *, name: str):
    await management_server(ctx).change_nickname(management_target(ctx, person), name)
    await ctx.reply(f"Updated nickname for user {person.id}.")


@bot.command()
@commands.check(is_admin)
async def resetnick(ctx: commands.Context, person: matador.User):
    await management_server(ctx).change_nickname(management_target(ctx, person), None)
    await ctx.reply(f"Reset nickname for user {person.id}.")


# ===== Channel and role management commands =====

@bot.command()
@commands.check(is_admin)
async def category(ctx: commands.Context, *, name: str):
    created = await management_server(ctx).create_category(name)
    await ctx.reply(f"Created category (ID: {created.id}).")


def category_id_for(server: matador.Server, value: str | None) -> str | None:
    if value is None:
        return None
    id_ = matador.utils.snowflake(value)
    channel = bot.get_channel(id_)
    if channel is None or channel.server_id != server.id or channel.kind != matador.ChannelKind.category:
        raise commands.BadArgument("Category must be visible in this server's cache")
    return id_


@bot.command()
@commands.check(is_admin)
async def textchannel(ctx: commands.Context, name: str, parent: str | None = None):
    server = management_server(ctx)
    channel = await server.create_text_channel(name, category=category_id_for(server, parent))
    await ctx.reply(f"Created text channel {channel.mention}.")


@bot.command()
@commands.check(is_admin)
async def voicechannel(ctx: commands.Context, name: str, parent: str | None = None):
    server = management_server(ctx)
    channel = await server.create_voice_channel(name, category=category_id_for(server, parent))
    await ctx.reply(f"Created voice channel {channel.mention}.")


@bot.command()
@commands.check(is_admin)
async def role(ctx: commands.Context, *, name: str):
    # Explicitly create a role without any permissions.
    created = await management_server(ctx).create_role(name, permissions=0)
    await ctx.reply(f"Created role (ID: {created.id}).")


def assignable_role(role: matador.Role) -> str:
    # Only roles explicitly approved by the operator may be assigned or removed.
    if role.id not in ASSIGNABLE_ROLES or role.id == ADMIN_SERVER:
        raise commands.CheckFailure("Role is not in the configured assignable role list")
    return role.id


@bot.command()
@commands.check(is_admin)
async def addrole(ctx: commands.Context, person: matador.User, role: matador.Role):
    await management_server(ctx).add_role(management_target(ctx, person), assignable_role(role))
    await ctx.reply(f"Assigned role {role.id} to user {person.id}.")


@bot.command()
@commands.check(is_admin)
async def removerole(ctx: commands.Context, person: matador.User, role: matador.Role):
    await management_server(ctx).remove_role(management_target(ctx, person), assignable_role(role))
    await ctx.reply(f"Removed role {role.id} from user {person.id}.")


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Set the MATADOR_TOKEN environment variable before starting the bot.")
    if bool(ADMIN_SERVER) != bool(ADMIN_IDS):
        raise SystemExit("Set MATADOR_ADMIN_SERVER and MATADOR_ADMIN_IDS together, or leave both unset.")
    if SYNC_COMMANDS:
        logger.info("Replacing this application's slash commands in scope: %s",
                    COMMAND_SERVER or "global")
    try:
        bot.run(TOKEN)
    except matador.HTTPException as exc:
        log_error("startup", exc)
        raise SystemExit(1) from None
