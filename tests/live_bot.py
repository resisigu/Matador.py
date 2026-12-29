"""Manual live test bot. Copy to live_bot.local.py before entering credentials."""

import asyncio
from getpass import getpass
import os
from uuid import uuid4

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
    debug=True,
)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")
    print(f"SDK version: {matador.__version__}; source: {matador.__file__}", flush=True)
    print(f"Cached servers: {len(bot.servers)}")
    print(f"Try {PREFIX}ping, {PREFIX}add 2 3, {PREFIX}echo hello, {PREFIX}card, {PREFIX}sdkhelp")
    if bot.auto_sync:
        print("Slash commands registered in the test server: /sdk_ping, /sdk_poll, /sdk_wait")
    else:
        print("Slash command sync disabled. Set APP_ID and TEST_SERVER_ID to test it.")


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



# These commands only run in the explicitly configured private test server.
# Created resources are retained, even on failure, for manual inspection.
@bot.command()
async def sdkhelp(ctx: commands.Context):
    await ctx.reply(
        "Live tests: !ping, !add 2 3, !echo hello, !card, "
        "!sdkinfo, !sdkmessage, !sdkresources. "
        "The last command creates a category, channel and role in TEST_SERVER_ID."
    )


def test_server(ctx: commands.Context):
    if not TEST_SERVER_ID or ctx.server is None or ctx.server.id != TEST_SERVER_ID:
        raise ValueError("This test is restricted to TEST_SERVER_ID")
    return ctx.server


@bot.command()
async def sdkinfo(ctx: commands.Context):
    server = test_server(ctx)
    await ctx.reply(
        f"SDK {matador.__version__}; server={server.name}; "
        f"cached channels={len(server.channels)}, categories={len(server.categories)}"
    )


@bot.command()
async def sdkmessage(ctx: commands.Context):
    test_server(ctx)
    channel = ctx.channel
    await channel.trigger_typing()
    msg = await channel.send("Matador.py message test")
    if msg is None:
        await ctx.reply("Send succeeded with no message ID; edit/pin/reaction/delete skipped.")
        return
    steps = [
        ("fetch", lambda: channel.fetch_message(msg.id)),
        ("edit", lambda: msg.edit("Matador.py edited message test")),
        ("reaction add", lambda: msg.add_reaction("👍")),
        ("reaction remove", lambda: msg.remove_reaction("👍")),
        ("pin", msg.pin), ("pins", channel.pins), ("unpin", msg.unpin),
        ("history", channel.history), ("delete", msg.delete),
    ]
    results = []
    for name, action in steps:
        try:
            await action()
            results.append(name + ": OK")
        except Exception as exc:
            results.append(name + ": " + (f"HTTP {exc.status}" if isinstance(exc, matador.HTTPException) else type(exc).__name__))
    await ctx.reply("Message test: " + "; ".join(results))


@bot.command()
async def sdkresources(ctx: commands.Context):
    server = test_server(ctx)
    suffix = uuid4().hex[:8]
    category = channel = role = None
    results = []
    async def step(name, action):
        try:
            value = await action()
            results.append(name + ": OK")
            return value
        except Exception as exc:
            results.append(name + ": " + (f"HTTP {exc.status}" if isinstance(exc, matador.HTTPException) else type(exc).__name__))
            return None

    category = await step("category create", lambda: server.create_category("sdk-" + suffix))
    role = await step("role create", lambda: server.create_role("sdk-" + suffix, permissions=0))
    if category is not None:
        results.append("category ID: " + category.id)
        await step("category rename", lambda: category.rename("sdk-renamed-" + suffix))
        channel = await step("text create", lambda: server.create_text_channel("sdk-" + suffix, category=category))
    if channel is not None:
        results.append("channel ID: " + channel.id)
        await step("topic", lambda: channel.set_topic("Matador.py live test"))
    if role is not None:
        results.append("role ID: " + role.id)
        await step("role edit", lambda: role.edit(name="sdk-renamed-" + suffix, permissions=0, hoist=True, mentionable=False))
    if role is not None and category is not None:
        await step("category overwrite", lambda: category.set_permissions(role, view_channels=False))
        await step("overwrite delete", lambda: category.delete_overwrite(role))
    if ctx.author is not None:
        await step("fetch member", lambda: server.fetch_member(ctx.author.id))
    print("[Live test] " + "; ".join(results), flush=True)
    await ctx.reply("Resource test: " + "; ".join(results) + ". Resources remain for inspection.")


if __name__ == "__main__":
    if bool(APP_ID) != bool(TEST_SERVER_ID):
        raise SystemExit("Set both APP_ID and TEST_SERVER_ID for slash command testing, or leave both empty.")
    if bot.auto_sync:
        print(f"WARNING: Replaces all commands of this app in test server {TEST_SERVER_ID}.")
        if input("Register test commands? [y/N] ").strip().lower() != "y":
            raise SystemExit("Command registration cancelled.")
    token = TOKEN or os.getenv("MATADOR_TOKEN") or getpass("Matador bot token: ")
    bot.run(token)
