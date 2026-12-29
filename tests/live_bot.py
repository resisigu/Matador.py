"""Manual live test bot. Copy to live_bot.local.py before entering credentials."""

import asyncio
from getpass import getpass
import os

import matador
from matador.ext import commands


# ===== Settings (edit only your gitignored live_bot.local.py copy) =====
TOKEN = ""            # Bot token from the Matador Developer Portal
APP_ID = ""           # Application ID (needed for slash command testing)
TEST_SERVER_ID = ""   # Private test server ID (needed for slash command testing)
PREFIX = "!"
# ======================================================================

APP_ID = APP_ID or os.getenv("MATADOR_APP_ID", "")
TEST_SERVER_ID = TEST_SERVER_ID or os.getenv("MATADOR_TEST_SERVER", "")

# Never replace global application commands from this manual test.
# Prefix commands and buttons also work without configuring slash commands.
bot = commands.Bot(
    command_prefix=PREFIX,
    app_id=APP_ID or None,
    command_server=TEST_SERVER_ID or None,
    auto_sync=bool(APP_ID and TEST_SERVER_ID),
)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")
    print(f"Cached servers: {len(bot.servers)}")
    print(f"Try {PREFIX}ping, {PREFIX}add 2 3, {PREFIX}echo hello, {PREFIX}card")
    if bot.auto_sync:
        print("Slash commands registered in the test server: /sdk_ping, /sdk_poll, /sdk_wait")
    else:
        print("Slash command sync disabled. Set APP_ID and TEST_SERVER_ID to test it.")


@bot.listen("raw_event")
async def debug_raw_event(event_type: str, data):
    normalized = event_type.upper().replace(".", "_")
    if "MESSAGE" in normalized:
        if isinstance(data, dict):
            content = data.get("content")
            nested = data.get("message")
            if content is None and isinstance(nested, dict):
                content = nested.get("content")
            author = data.get("author")
            print(
                f"[RAW MESSAGE EVENT] type={event_type!r} "
                f"keys={sorted(data.keys())} "
                f"content={content!r} "
                f"author_id={author.get('id') if isinstance(author, dict) else None}"
            )
        else:
            print(f"[RAW MESSAGE EVENT] type={event_type!r} payload_type={type(data).__name__}")


@bot.listen("message")
async def debug_message(message: matador.Message):
    author = message.author
    print(
        f"[MESSAGE] channel={message.channel_id} "
        f"author={author.name if author else 'unknown'} "
        f"bot={author.bot if author else 'unknown'} "
        f"content={message.content!r}"
    )


@bot.command()
async def ping(ctx: commands.Context):
    await ctx.reply("Pong!")


@bot.command()
async def add(ctx: commands.Context, a: int, b: int):
    await ctx.reply(f"{a} + {b} = {a + b}")


@bot.command()
async def echo(ctx: commands.Context, *, text: str):
    await ctx.reply(text)


@bot.command()
async def card(ctx: commands.Context):
    await ctx.send(
        card=matador.Card(title="Matador.py test", text="Try the interactive components.")
        .add_field(name="Version", value=matador.__version__),
        buttons=[
            matador.Button("Click me", id="sdk:click", main=True),
            matador.Button("Show form", id="sdk:form"),
        ],
        menus=[
            matador.Menu(id="sdk:menu", hint="Pick one")
            .add_choice(value="one", label="One")
            .add_choice(value="two", label="Two")
        ],
    )


@bot.button("sdk:click")
async def click(interaction: matador.Interaction):
    await interaction.reply("Button works!", private=True)


@bot.button("sdk:form")
async def show_form(interaction: matador.Interaction):
    form = matador.Form("sdk:feedback", "Test form").add_field(
        id="message", label="Your message", long=True
    )
    await interaction.show_form(form)


@bot.form("sdk:feedback")
async def feedback(interaction: matador.Interaction):
    await interaction.reply(
        f"Form received: {interaction.options.get('message', '')}", private=True
    )


@bot.menu("sdk:menu")
async def select_menu(interaction: matador.Interaction):
    await interaction.reply(f"Selected: {', '.join(map(str, interaction.values))}", private=True)


@bot.slash_command(about="Test a slash command")
async def sdk_ping(interaction: matador.Interaction):
    await interaction.reply("Pong!", private=True)


@bot.slash_command(about="Test command options and cards")
async def sdk_poll(interaction: matador.Interaction, question: str):
    await interaction.reply(
        card=matador.Card(title=question),
        buttons=[
            matador.Button("Yes", id="sdk:yes", main=True),
            matador.Button("No", id="sdk:no", color="red"),
        ],
    )


@bot.button("sdk:yes")
async def yes(interaction: matador.Interaction):
    await interaction.reply("You chose Yes.", private=True)


@bot.button("sdk:no")
async def no(interaction: matador.Interaction):
    await interaction.reply("You chose No.", private=True)


@bot.slash_command(about="Test a deferred interaction response")
async def sdk_wait(interaction: matador.Interaction):
    await interaction.defer(private=True)
    await asyncio.sleep(2)
    await interaction.edit_response("Deferred response works!")


@bot.event
async def on_error(event, error):
    # Avoid printing credentials or interaction tokens in raw exceptions.
    detail = f"HTTP {error.status}, code={error.code}" if isinstance(error, matador.HTTPException) else type(error).__name__
    print(f"[ERROR] {event}: {detail}")


if __name__ == "__main__":
    if bool(APP_ID) != bool(TEST_SERVER_ID):
        raise SystemExit("Set both APP_ID and TEST_SERVER_ID for slash command testing, or leave both empty.")
    if bot.auto_sync:
        print(f"WARNING: Replaces all commands of this app in test server {TEST_SERVER_ID}.")
        if input("Register test commands? [y/N] ").strip().lower() != "y":
            raise SystemExit("Command registration cancelled.")
    token = TOKEN or os.getenv("MATADOR_TOKEN") or getpass("Matador bot token: ")
    bot.run(token)
