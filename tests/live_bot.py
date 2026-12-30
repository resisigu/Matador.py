"""Manual live test bot. Copy to live_bot.local.py before entering credentials."""

import asyncio
from getpass import getpass
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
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
        "!sdkinfo, !sdkmessage, !sdkresources, !sdkdelete. "
        "Resource tests create objects in TEST_SERVER_ID; !sdkdelete removes only objects created by this process."
    )


def test_server(ctx: commands.Context):
    if not TEST_SERVER_ID or ctx.server is None or ctx.server.id != TEST_SERVER_ID:
        raise ValueError("This test is restricted to TEST_SERVER_ID")
    return ctx.server


# Store only resources created by this running probe. Never delete existing objects.
_created = {}


def error_summary(exc):
    if isinstance(exc, matador.HTTPException):
        code = str(exc.code or "unknown")
        if code == bot.http.token or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", code):
            code = "redacted"
        return f"HTTP {exc.status} ({code})"
    return type(exc).__name__


async def probe(results, name, action):
    try:
        value = await action()
        result = "OK"
        if value is None:
            result = "OK (no response body/object)"
        results.append(f"{name}: {result}")
        print(f"[API audit] {name}: {result}", flush=True)
        return True, value
    except Exception as exc:
        detail = error_summary(exc)
        results.append(f"{name}: {detail}")
        # Keep detailed messages in the local terminal only. Never log raw
        # bodies, interaction paths, exception traces or credentials.
        if isinstance(exc, matador.HTTPException):
            message = re.sub(r"https?://\S+|/api/v1/interactions/\S+", "[redacted URL]", exc.message)
            token = bot.http.token
            if token:
                message = message.replace(token, "[redacted token]")
            message = " ".join(message.split())[:300]
            print(f"[API audit] {name}: {detail}; message={message!r}", flush=True)
        else:
            print(f"[API audit] {name}: {detail}", flush=True)
        return False, None


async def report(ctx, title, results):
    print(f"[API audit] {title}: " + "; ".join(results), flush=True)
    # Keep chat replies short even if many independent API checks fail.
    chunk = title
    for line in results:
        if len(chunk) + len(line) > 900:
            await ctx.reply(chunk)
            chunk = title + " (continued)"
        chunk += "\n" + line
    await ctx.reply(chunk)


def record(server, kind, obj):
    _created.setdefault(server.id, []).append((kind, obj))
    print(f"[API audit] retained {kind} ID={obj.id}", flush=True)


def show_role_evidence(server, member):
    # These are the visible role masks, not an effective-permission calculation.
    # Missing or filtered READY roles are explicitly reported.
    raw_roles = server.raw.get("roles")
    if isinstance(raw_roles, dict):
        raw_roles = list(raw_roles.values())
    if not isinstance(raw_roles, list):
        print("[API audit] READY does not expose server role definitions", flush=True)
        return
    ids = {str(r.get("id")) if isinstance(r, dict) else str(r) for r in member.roles}
    ids.add(server.id)
    seen = set()
    mask = 0
    for r in raw_roles:
        if not isinstance(r, dict) or str(r.get("id")) not in ids:
            continue
        try:
            mask |= int(r["permissions"])
            seen.add(str(r["id"]))
        except (KeyError, TypeError, ValueError):
            continue
    flags = matador.Permissions(mask)
    print(f"[API audit] visible role IDs={sorted(ids)}; mask={mask}; missing={sorted(ids - seen)}; "
          f"administrator={bool(flags & matador.Permissions.ADMINISTRATOR)}; "
          f"manage_channels={bool(flags & matador.Permissions.MANAGE_CHANNELS)}; "
          f"manage_roles={bool(flags & matador.Permissions.MANAGE_ROLES)} "
          "(raw evidence only; not effective permissions)", flush=True)


@bot.command()
async def sdkinfo(ctx: commands.Context):
    server = test_server(ctx)
    results = []
    await probe(results, "GET /bot", lambda: bot.request("GET", "/api/v1/bot"))
    if bot.user is not None:
        ok, member = await probe(results, "fetch bot member", lambda: server.fetch_member(bot.user.id))
        if ok and member is not None:
            show_role_evidence(server, member)
    await report(ctx, f"SDK {matador.__version__}; server={server.name}; "
                 f"cached channels={len(server.channels)}, categories={len(server.categories)}", results)


@bot.command()
async def sdkmessage(ctx: commands.Context):
    test_server(ctx)
    channel = ctx.channel
    results = []
    await probe(results, "typing", channel.trigger_typing)
    await probe(results, "history", channel.history)
    await probe(results, "pins", channel.pins)
    _, msg = await probe(results, "send", lambda: channel.send("Matador.py message test"))
    if msg is not None:
        for name, action in [
            ("fetch", lambda: channel.fetch_message(msg.id)),
            ("edit", lambda: msg.edit("Matador.py edited message test")),
            ("reaction add", lambda: msg.add_reaction("👍")),
            ("reaction remove", lambda: msg.remove_reaction("👍")),
            ("pin", msg.pin), ("unpin", msg.unpin), ("delete", msg.delete),
        ]:
            await probe(results, name, action)
    else:
        results.append("fetch/edit/reaction/pin/delete: SKIP (no message ID)")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "matador-sdk-probe.txt"
        path.write_text("Matador.py live upload probe", encoding="utf-8")
        ok, uploaded = await probe(results, "file upload", lambda: channel.upload(path))
        file_id = uploaded.get("id") if isinstance(uploaded, dict) else uploaded
        if ok and isinstance(file_id, (str, int)) and not isinstance(file_id, bool):
            _, attachment = await probe(results, "send attachment",
                                        lambda: channel.send("SDK file probe", files=[str(file_id)]))
            if attachment is not None:
                await probe(results, "delete attachment message", attachment.delete)
        elif ok:
            results.append("send attachment: SKIP (unknown upload receipt)")
    await report(ctx, "Message test", results)


@bot.command()
async def sdkresources(ctx: commands.Context):
    server = test_server(ctx)
    suffix = uuid4().hex[:8]
    results = []
    if bot.user is not None:
        ok, member = await probe(results, "fetch bot member", lambda: server.fetch_member(bot.user.id))
        if ok and member is not None:
            show_role_evidence(server, member)
    if ctx.author is not None:
        await probe(results, "fetch caller member", lambda: server.fetch_member(ctx.author.id))

    # The official documentation shows kind=text. Test this baseline even if
    # the experimental category or role routes are forbidden.
    _, text = await probe(results, "standalone text create",
                          lambda: server.create_text_channel("sdk-text-" + suffix))
    if text is not None:
        record(server, "text", text)
        await probe(results, "text rename", lambda: text.rename("sdk-renamed-" + suffix))
        await probe(results, "text topic", lambda: text.set_topic("Matador.py live test"))
    _, category = await probe(results, "category create",
                              lambda: server.create_category("sdk-category-" + suffix))
    if category is not None:
        record(server, "category", category)
        await probe(results, "category rename", lambda: category.rename("sdk-category-renamed-" + suffix))
        _, child = await probe(results, "nested text create",
                               lambda: server.create_text_channel("sdk-child-" + suffix, category=category))
        if child is not None:
            record(server, "text", child)
    else:
        results.append("nested text create: SKIP (no category ID)")

    _, voice = await probe(results, "voice create", lambda: server.create_voice_channel("sdk-voice-" + suffix))
    if voice is not None:
        record(server, "voice", voice)

    _, role = await probe(results, "role create", lambda: server.create_role("sdk-role-" + suffix, permissions=0))
    if role is not None:
        record(server, "role", role)
        await probe(results, "role edit", lambda: role.edit(name="sdk-role-renamed-" + suffix,
                                                            permissions=0, hoist=True, mentionable=False))
        # The new unprivileged role is not used by other members.
        for label, channel in (("category", category), ("text", text)):
            if channel is not None:
                await probe(results, label + " overwrite", lambda: channel.set_permissions(role, view_channels=False))
                await probe(results, label + " overwrite delete", lambda: channel.delete_overwrite(role))
        if bot.user is not None:
            ok, _ = await probe(results, "grant new zero-permission role to bot", lambda: server.add_role(bot.user.id, role))
            if ok:
                await probe(results, "remove new role from bot", lambda: server.remove_role(bot.user.id, role))
    else:
        results.append("role edit/assignment/overwrites: SKIP (no role ID)")
    await report(ctx, "Resource test (created objects retained; !sdkdelete cleans up this process only)", results)


@bot.command()
async def sdkdelete(ctx: commands.Context):
    server = test_server(ctx)
    results = []
    resources = _created.get(server.id, [])
    # Delete channels before categories and roles, and keep failed entries.
    failed = []
    for kind in ("text", "voice", "category", "role"):
        for item_kind, obj in resources:
            if item_kind != kind:
                continue
            action = (lambda: server.delete_role(obj)) if kind == "role" else obj.delete
            ok, _ = await probe(results, f"delete {kind} {obj.id}", action)
            if not ok:
                failed.append((kind, obj))
    _created[server.id] = failed
    await report(ctx, "Delete test", results or ["No resources from this process"])


if __name__ == "__main__":
    if APP_ID and not TEST_SERVER_ID:
        raise SystemExit("Set TEST_SERVER_ID if APP_ID is set. Set only TEST_SERVER_ID for prefix probes.")
    if bot.auto_sync:
        print(f"WARNING: Replaces all commands of this app in test server {TEST_SERVER_ID}.")
        if input("Register test commands? [y/N] ").strip().lower() != "y":
            raise SystemExit("Command registration cancelled.")
    token = TOKEN or os.getenv("MATADOR_TOKEN") or getpass("Matador bot token: ")
    bot.run(token)

