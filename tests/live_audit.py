"""Manual live test bot. Copy to live_audit.local.py before entering credentials."""

import asyncio
from getpass import getpass
import os
import re
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import matador
from matador.ext import commands


# ===== Settings (edit only your gitignored live_audit.local.py copy) =====
TOKEN = ""            # Bot token from the Matador Developer Portal
APP_ID = ""           # Application ID (needed for slash command testing)
TEST_SERVER_ID = ""   # Private test server ID (needed for slash command testing)
TEST_OPERATOR_ID = "" # User ID allowed to run moderation probes
TEST_TARGET_BOT_ID = "" # User ID of a separate disposable test bot (not app ID)
PREFIX = "!"
# ======================================================================

APP_ID = APP_ID or os.getenv("MATADOR_APP_ID", "")
TEST_SERVER_ID = TEST_SERVER_ID or os.getenv("MATADOR_TEST_SERVER", "")
TEST_OPERATOR_ID = TEST_OPERATOR_ID or os.getenv("MATADOR_TEST_OPERATOR", "")
TEST_TARGET_BOT_ID = TEST_TARGET_BOT_ID or os.getenv("MATADOR_TEST_TARGET_BOT", "")
_moderation_lock = asyncio.Lock()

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
    if TEST_OPERATOR_ID and TEST_TARGET_BOT_ID:
        print("Moderation probes: !sdkmoderation, !sdkban confirm, !sdkunban confirm, !sdkkick confirm")
    if bot.auto_sync:
        print("Slash commands registered in the test server: /sdk_ping, /sdk_poll, /sdk_wait, /sdk_lifecycle")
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


@bot.slash_command(about="Test response creation, editing and deletion")
async def sdk_lifecycle(interaction: matador.Interaction):
    await interaction.reply("Interaction lifecycle test", private=True)
    await interaction.edit_response("Interaction response edit works!")
    await asyncio.sleep(2)
    await interaction.delete_response()
    print("[API audit] interaction create/edit/delete: OK", flush=True)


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
        "Moderation (configured operator/target only): !sdkmoderation, !sdkban confirm, "
        "!sdkunban confirm, !sdkkick confirm. "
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


async def find_own_probe_message(channel, content):
    # An empty success response may not contain a message receipt.
    if bot.user is None:
        raise ValueError("Missing bot identity")
    matches = [msg for msg in await channel.history()
               if msg.content == content and msg.author is not None and msg.author.id == bot.user.id]
    if len(matches) != 1:
        raise ValueError("Cannot uniquely identify the test message")
    return matches[0]


@bot.command()
async def sdkmessage(ctx: commands.Context):
    test_server(ctx)
    channel = ctx.channel
    results = []
    await probe(results, "typing", channel.trigger_typing)
    await probe(results, "history", channel.history)
    await probe(results, "pins", channel.pins)
    content = "Matador.py message test " + uuid4().hex
    ok, msg = await probe(results, "send", lambda: channel.send(content))
    if ok and msg is None:
        _, msg = await probe(results, "find sent message", lambda: find_own_probe_message(channel, content))
    if msg is not None:
        for name, action in [
            ("fetch", lambda: channel.fetch_message(msg.id)),
            ("edit", lambda: msg.edit(content + " edited")),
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
            content = "SDK file probe " + uuid4().hex
            ok, attachment = await probe(results, "send attachment",
                                         lambda: channel.send(content, files=[str(file_id)]))
            if ok and attachment is None:
                _, attachment = await probe(results, "find attachment message",
                                             lambda: find_own_probe_message(channel, content))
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


def moderation_server(ctx):
    server = test_server(ctx)
    if not TEST_OPERATOR_ID or not TEST_TARGET_BOT_ID:
        raise ValueError("Set TEST_OPERATOR_ID and TEST_TARGET_BOT_ID first")
    if ctx.author is None or ctx.author.id != TEST_OPERATOR_ID or ctx.author.bot:
        raise ValueError("Only the configured test operator can run moderation probes")
    if bot.user is None or bot.user.id == TEST_TARGET_BOT_ID:
        raise ValueError("The target must be a separate test bot")
    return server


async def fetch_target(server):
    member = await server.fetch_member(TEST_TARGET_BOT_ID)
    if not member.bot or member.id != TEST_TARGET_BOT_ID:
        raise ValueError("The configured target is not a verified bot member")
    return member


async def verify_target_absent(server):
    try:
        await server.fetch_member(TEST_TARGET_BOT_ID)
    except matador.HTTPException as exc:
        if exc.status == 404:
            return
        raise
    raise RuntimeError("Target is still a member")


async def verify_ban(server, expected):
    bans = await bot.request("GET", f"/api/v1/servers/{server.id}/bans")
    if not isinstance(bans, list):
        raise ValueError("Unexpected ban list response")
    present = any(isinstance(entry, dict) and isinstance(entry.get("user"), dict)
                  and str(entry["user"].get("id")) == TEST_TARGET_BOT_ID
                  for entry in bans)
    if present != expected:
        raise RuntimeError("Unexpected target ban state")


async def verify_member_state(server, field, expected):
    member = await fetch_target(server)
    value = getattr(member, field)
    if value != expected:
        raise RuntimeError(f"Unexpected {field} after update")


async def verify_timeout(server):
    member = await fetch_target(server)
    if member.timeout_until is None or member.timeout_until <= int(time.time()):
        raise RuntimeError("Timeout was not applied")


@bot.command()
async def sdkmoderation(ctx: commands.Context):
    """Test and restore the separate test bot's nickname and one-minute timeout."""
    server = moderation_server(ctx)
    results = []
    async with _moderation_lock:
        ok, member = await probe(results, "verify target bot", lambda: fetch_target(server))
        if ok:
            original_nick = member.nick
            test_nick = "sdk-test-" + uuid4().hex[:8]
            try:
                ok, _ = await probe(results, "nickname change", lambda: member.change_nickname(test_nick))
                if ok:
                    await probe(results, "verify nickname", lambda: verify_member_state(server, "nick", test_nick))
            finally:
                await probe(results, "restore nickname", lambda: member.change_nickname(original_nick))
                await probe(results, "verify restored nickname", lambda: verify_member_state(server, "nick", original_nick))
            if member.timeout_until is not None:
                results.append("timeout: SKIP (target already has a timeout)")
            else:
                try:
                    ok, _ = await probe(results, "timeout 1 minute", lambda: member.timeout(1))
                    if ok:
                        await probe(results, "verify timeout", lambda: verify_timeout(server))
                finally:
                    await probe(results, "clear timeout", member.clear_timeout)
                    await probe(results, "verify cleared timeout", lambda: verify_member_state(server, "timeout_until", None))
    await report(ctx, "Moderation test (nickname and timeout)", results)


@bot.command()
async def sdkban(ctx: commands.Context, confirmation: str = ""):
    """Ban the configured test bot, verify, and immediately attempt unban."""
    server = moderation_server(ctx)
    if confirmation != "confirm":
        await ctx.reply("Use !sdkban confirm. This removes the test bot; re-invite it afterwards.")
        return
    results = []
    async with _moderation_lock:
        ok, member = await probe(results, "verify target bot", lambda: fetch_target(server))
        if ok:
            ok, _ = await probe(results, "verify not already banned", lambda: verify_ban(server, False))
            if ok:
                try:
                    ok, _ = await probe(results, "ban", member.ban)
                    if ok:
                        await probe(results, "verify banned member absent", lambda: verify_target_absent(server))
                        await probe(results, "verify ban list", lambda: verify_ban(server, True))
                finally:
                    await probe(results, "unban", member.unban)
                    await probe(results, "verify ban removed", lambda: verify_ban(server, False))
    await report(ctx, "Ban/unban test (re-invite the test bot afterwards)", results)


@bot.command()
async def sdkunban(ctx: commands.Context, confirmation: str = ""):
    """Recovery if the paired ban/unban probe was interrupted."""
    server = moderation_server(ctx)
    if confirmation != "confirm":
        await ctx.reply("Use !sdkunban confirm for the configured target bot only.")
        return
    results = []
    async with _moderation_lock:
        ok, _ = await probe(results, "verify target ban", lambda: verify_ban(server, True))
        if ok:
            await probe(results, "unban", lambda: server.unban(TEST_TARGET_BOT_ID))
            await probe(results, "verify ban removed", lambda: verify_ban(server, False))
    await report(ctx, "Unban recovery test", results)


@bot.command()
async def sdkkick(ctx: commands.Context, confirmation: str = ""):
    """Kick only the configured separate test bot."""
    server = moderation_server(ctx)
    if confirmation != "confirm":
        await ctx.reply("Use !sdkkick confirm. Re-invite the test bot afterwards.")
        return
    results = []
    async with _moderation_lock:
        ok, member = await probe(results, "verify target bot", lambda: fetch_target(server))
        if ok:
            ok, _ = await probe(results, "kick", member.kick)
            if ok:
                await probe(results, "verify kicked member absent", lambda: verify_target_absent(server))
    await report(ctx, "Kick test (re-invite the test bot afterwards)", results)


if __name__ == "__main__":
    if bool(TEST_OPERATOR_ID) != bool(TEST_TARGET_BOT_ID):
        raise SystemExit("Set both TEST_OPERATOR_ID and TEST_TARGET_BOT_ID, or leave both empty.")
    if TEST_TARGET_BOT_ID and not TEST_SERVER_ID:
        raise SystemExit("Moderation tests require TEST_SERVER_ID.")
    if APP_ID and not TEST_SERVER_ID:
        raise SystemExit("Set TEST_SERVER_ID if APP_ID is set. Set only TEST_SERVER_ID for prefix probes.")
    if bot.auto_sync:
        print(f"WARNING: Replaces all commands of this app in test server {TEST_SERVER_ID}.")
        if input("Register test commands? [y/N] ").strip().lower() != "y":
            raise SystemExit("Command registration cancelled.")
    token = TOKEN or os.getenv("MATADOR_TOKEN") or getpass("Matador bot token: ")
    bot.run(token)

