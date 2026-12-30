import asyncio
import hashlib
import contextlib
import io
import hmac
import json
import tempfile
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

from aiohttp import web

import matador
from matador.ext import commands
from matador.http import retry_delay
from matador.ui import message_payload


class BuildersTest(unittest.TestCase):
    def test_payload_and_limits(self):
        card = matador.Card("Hello", "World", "#fc2673").add_field(name="a", value="b")
        button = matador.Button("Click", id="x", main=True)
        menu = matador.Menu("pick", "Choice").add_choice(value="a", label="A")
        payload = message_payload("", card=card, buttons=[button], menus=[menu],
                                  files=[1, "2"], reply_to=3, previews=False)
        self.assertEqual(payload["content"], "")
        self.assertEqual(payload["files"], ["1", "2"])
        self.assertEqual(payload["reply_to"], "3")
        self.assertEqual(payload["cards"][0]["fields"], [{"name": "a", "value": "b"}])
        self.assertEqual(payload["buttons"][0], {"label": "Click", "id": "x", "main": True})
        self.assertEqual(payload["menus"][0]["choices"], [{"value": "a", "label": "A"}])
        self.assertFalse(payload["previews"])
        self.assertEqual(message_payload(cards=[]), {"cards": []})
        with self.assertRaises(ValueError):
            message_payload(cards=[card] * 11)
        with self.assertRaises(ValueError):
            matador.Button("Missing")

    def test_signature(self):
        body, key, now = b'{"id":"1"}', b"secret", 1700000000
        sig = hmac.new(key, str(now).encode() + b"." + body, hashlib.sha256).hexdigest()
        header = f"t={now},v1={sig}"
        self.assertTrue(matador.verify_signature(key, header, body, now=now))
        self.assertFalse(matador.verify_signature(key, header, body + b" ", now=now))
        self.assertFalse(matador.verify_signature(key, header, body, now=now + 301))
        self.assertFalse(matador.verify_signature(key, header, body, now=now - 301))
        self.assertFalse(matador.verify_signature(key, "t=invalid,v1=abc", body, now=now))

    def test_pkce(self):
        verifier, challenge = matador.pkce_pair()
        self.assertGreaterEqual(len(verifier), 43)
        self.assertEqual(len(challenge), 43)
        oauth = matador.OAuthClient("1", "https://example.com/callback")
        query = parse_qs(urlsplit(oauth.authorize_url(scopes=["identify"],
                                                    state="unique-state", challenge=challenge)).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["state"], ["unique-state"])

    def test_permission_flags(self):
        P = matador.Permissions
        self.assertEqual(int(P.ADMINISTRATOR), 1)
        self.assertEqual(int(P.VIEW_CHANNELS | P.SEND_MESSAGES), 3072)
        self.assertTrue(P.from_flags(send_messages=True).contains(P.SEND_MESSAGES))
        self.assertEqual(P(1 << 63).with_flags(view_channels=True).to_dict(),
                         str((1 << 63) | 1024))
        self.assertEqual(P.VIEW_CHANNELS.with_flags(view_channels=False), P.NONE)
        self.assertEqual(matador.PermissionOverwrite.from_flags(
            1, view_channels=True, send_messages=False, read_history=None).to_dict(),
            {"target": "1", "member": False, "allow": "1024", "deny": "2048"})
        for value in (-1, 2**64, "no", " 1"):
            with self.assertRaises(ValueError):
                matador.PermissionOverwrite(1, allow=value).to_dict()
        for value in (True, 1.5):
            with self.assertRaises(TypeError):
                matador.PermissionOverwrite(1, allow=value).to_dict()
        with self.assertRaises(ValueError):
            matador.PermissionOverwrite(1, allow=1, deny=1).to_dict()
        with self.assertRaises(ValueError):
            P.from_flags(invented_permission=True)
        with self.assertRaises(TypeError):
            P.from_flags(view_channels=1)

    def test_ids(self):
        self.assertEqual(matador.utils.mention(123), "<@123>")
        self.assertEqual(matador.utils.role_mention("123"), "<@&123>")
        with self.assertRaises(ValueError):
            matador.utils.snowflake(2**64)
        with self.assertRaises(ValueError):
            matador.utils.snowflake("../")
        self.assertEqual(matador.PermissionOverwrite(1, True, 1024, 0).to_dict(),
                         {"target": "1", "member": True, "allow": "1024", "deny": "0"})
        self.assertEqual(retry_delay("nan"), 1)
        self.assertEqual(retry_delay("0"), 0)


class MockIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.gateway_connections = 0

        async def handle(request):
            path = request.path
            auth = request.headers.get("Authorization")
            if path == "/api/v1/gateway":
                self.assertEqual(auth, "Bot test-token")
                self.gateway_connections += 1
                ws = web.WebSocketResponse()
                await ws.prepare(request)
                await ws.send_json({"t": "READY", "d": {
                    "me": {"id": "1", "name": "Bot"},
                    "dms": [{"id": "15"}],
                    "servers": [{"id": "2", "name": "Test",
                                 "channels": [{"id": "3", "name": "general"}]}],
                }})
                await ws.send_json({"t": "MESSAGE_CREATE", "d": {
                    "id": "14", "channel_id": "3", "content": "!ping", "author": {"id": "5"},
                }})
                await ws.send_bytes(json.dumps({"t": "MESSAGE_CREATE", "d": {
                    "id": "4", "channel_id": "3", "content": '!add 2 3',
                    "author": {"id": "5"},
                }}).encode())
                await ws.send_json({"t": "INTERACTION", "d": {
                    "id": "6", "token": "abc", "kind": "chat", "name": "echo",
                    "options": [{"name": "text", "value": "hello"}],
                }})
                await ws.send_json({"t": "FUTURE_EVENT", "d": {"unknown": 42}})
                async for _ in ws:
                    pass
                return ws
            body = await request.json() if request.can_read_body and request.content_type == "application/json" else None
            self.calls.append((request.method, path, auth, body, dict(request.query)))
            if path.startswith("/api/v1/interactions/"):
                self.assertIsNone(auth)
                return web.json_response({"ok": True})
            if path.startswith("/hook"):
                self.assertIsNone(auth)
                return web.json_response({"id": "10"})
            self.assertEqual(auth, "Bot test-token")
            if path == "/api/v1/bot":
                return web.json_response({"id": "9"})
            if path == "/retry":
                if len([c for c in self.calls if c[1] == path]) == 1:
                    return web.json_response({"code": "slow_down", "message": "Wait"},
                                             status=429, headers={"Retry-After": "0"})
                return web.json_response({"ok": True})
            if path == "/forbidden":
                return web.json_response({"code": "not_allowed", "message": "No"}, status=403)
            if path == "/failure":
                return web.json_response({"message": "Unavailable"}, status=503)
            if path.endswith("/commands"):
                return web.json_response([])
            if path.endswith("/channels"):
                if body.get("kind") == "category":
                    return web.json_response("12")
                return web.json_response({"id": "13", "name": body["name"]})
            if path == "/api/v1/servers/2/roles" and request.method == "POST":
                return web.json_response("71")
            if path == "/api/v1/servers/2/roles" and request.method == "PUT":
                return web.Response(status=204)
            if request.method == "PUT" and "/bans/" in path and body is None:
                return web.Response(status=415)
            if request.method in ("PUT", "DELETE") and (
                "/roles/" in path or "/bans/" in path or "/overwrites/" in path
                or "/reactions/" in path or "/pins/" in path or "/messages/" in path
                or "/members/" in path or path == "/api/v1/channels/13"
            ):
                return web.Response(status=204)
            if request.method == "PATCH" and ("/roles/" in path or "/members/" in path or path in ("/api/v1/channels/12", "/api/v1/channels/13")):
                return web.Response(status=204)
            if path == "/api/v1/channels/13/typing" and request.method == "POST":
                return web.Response(status=204)
            if path in ("/api/v1/channels/13/messages", "/api/v1/channels/13/pins") and request.method == "GET":
                return web.json_response([{"id": "22", "channel_id": "13", "content": "hello"}])
            if "/members/" in path:
                return web.json_response({"user": {"id": "5", "name": "Tester"}, "roles": ["7"]})
            if path.endswith("/files"):
                self.assertEqual(request.query["name"], "example.txt")
                self.assertEqual(await request.read(), b"upload")
                return web.json_response({"id": "88"})
            if path.endswith("/messages/44") and request.method == "GET":
                return web.json_response({"id": "44", "channel_id": "3", "author": {"id": "5"}})
            if path.endswith("/messages/45") and request.method == "GET":
                return web.json_response({"id": "45", "channel_id": "3"})
            if (request.method in ("POST", "PATCH") and (body or {}).get("content") == "empty response"):
                return web.Response(status=204)
            if "/messages" in path:
                return web.json_response({"id": "10", "channel_id": "3",
                                          "content": (body or {}).get("content", "")})
            return web.Response(status=404)

        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", handle)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.base = f"http://127.0.0.1:{self.runner.addresses[0][1]}"
        self.client = matador.Client(base_url=self.base)

    async def asyncTearDown(self):
        await self.client.close()
        await self.runner.cleanup()

    async def test_rest(self):
        await self.client.login("test-token")
        self.assertEqual(self.client.app_id, "9")
        message = await self.client.send_message(3, "Hello", previews=False)
        self.assertEqual(message.id, "10")
        await message.reply("Reply")
        self.assertEqual(self.calls[-1][3]["reply_to"], "10")
        await message.edit("Edited", cards=[])
        self.assertEqual(self.calls[-1][3], {"content": "Edited", "cards": []})
        await self.client.fetch_message(3, 10)
        channel = await self.client.create_channel(2, "ticket", overwrites=[
            matador.PermissionOverwrite(2, False, 0, 1024)
        ])
        self.assertEqual(channel.id, "13")
        self.assertEqual(channel.server_id, "2")
        member = await self.client.fetch_member(2, 5)
        self.assertEqual(member.name, "Tester")
        self.assertEqual(member.id, "5")
        self.assertEqual(await self.client.request("GET", "/retry"), {"ok": True})
        with self.assertRaises(matador.Forbidden) as cm:
            await self.client.request("GET", "/forbidden")
        self.assertEqual(cm.exception.code, "not_allowed")
        with self.assertRaises(matador.ServerError):
            await self.client.request("POST", "/failure", json={})
        self.assertEqual(len([c for c in self.calls if c[1] == "/failure"]), 1)

    async def test_interaction(self):
        interaction = matador.Interaction(self.client, {"id": "6", "token": "abc",
                                                        "options": {"text": "hi"}})
        self.assertEqual(interaction.options, {"text": "hi"})
        await interaction.defer(private=True)
        self.assertEqual(self.calls[-1][3], {"wait": True, "private": True})
        await interaction.edit_response("done")
        with self.assertRaises(matador.InteractionResponded):
            await interaction.reply("duplicate")
        await interaction.delete_response()
        self.assertEqual(self.calls[-1][0], "DELETE")
        interaction = matador.Interaction(self.client, {"id": "6", "token": "abc"})
        await interaction.respond("updated", update=True)
        await interaction.edit_response("updated again")
        self.assertTrue(self.calls[-1][3]["update"])

    async def test_webhook(self):
        webhook = matador.Webhook(self.base + "/hook")
        await webhook.send("Hello", name="CI")
        await webhook.edit_message(10, "Updated")
        await webhook.delete_message(10)
        self.assertEqual([c[0] for c in self.calls], ["POST", "PATCH", "DELETE"])

    async def test_gateway_and_commands(self):
        bot = commands.Bot("!", base_url=self.base, command_server="2")
        ready, prefix, slash, unknown, text_prefix = [asyncio.Event() for _ in range(5)]
        errors = []

        @bot.event
        async def on_ready():
            self.assertEqual(bot.user.id, "1")
            self.assertTrue(bot.is_ready())
            self.assertEqual(bot.get_channel(3).name, "general")
            self.assertEqual(bot.get_channel(15).id, "15")
            self.assertEqual(bot.app_id, "9")
            ready.set()

        @bot.command()
        async def ping(ctx):
            await ctx.reply("Pong!")
            text_prefix.set()

        @bot.command()
        async def add(ctx, a: int, b: int):
            await ctx.reply(str(a + b))
            prefix.set()

        @bot.slash_command(about="Echo text")
        async def echo(interaction, text: str):
            await interaction.respond(text, private=True)
            slash.set()

        @bot.listen("future_event")
        async def unknown_event(data):
            self.assertEqual(data, {"unknown": 42})
            unknown.set()

        @bot.event
        async def on_error(event, error):
            errors.append(error)

        task = asyncio.create_task(bot.start("test-token", reconnect=False))
        try:
            await asyncio.wait_for(asyncio.gather(ready.wait(), prefix.wait(), slash.wait(), unknown.wait(), text_prefix.wait()), 3)
            self.assertEqual(errors, [])
            self.assertEqual(bot.gateway_event_counts["MESSAGE_CREATE"], 2)
            sync = next(c for c in self.calls if c[1].endswith("/commands"))
            self.assertEqual(sync[4], {"server": "2"})
            self.assertEqual(sync[3][0]["options"][0]["kind"], "text")
            self.assertEqual(sync[3][0]["options"][0]["required"], True)
            self.assertTrue(any(c[3] == {"content": "5", "reply_to": "4"} for c in self.calls))
            self.assertTrue(any(c[3] == {"content": "Pong!", "reply_to": "14"} for c in self.calls))
            self.assertTrue(any(c[3] == {"content": "hello", "private": True} for c in self.calls))
        finally:
            await bot.close()
            await asyncio.wait_for(task, 3)
        self.assertTrue(bot.is_closed())

    async def test_wait_for_and_components(self):
        bot = commands.Bot(base_url=self.base, auto_sync=False)
        waiter = asyncio.create_task(bot.wait_for("raw_event", check=lambda kind, data: kind == "X", timeout=1))
        await asyncio.sleep(0)
        bot.dispatch("raw_event", "Y", {})
        bot.dispatch("raw_event", "X", {"key": "value"})
        self.assertEqual(await waiter, ("X", {"key": "value"}))

        @bot.button("yes")
        async def yes(interaction):
            await interaction.respond("yes", private=True)

        await bot.process_interaction(matador.Interaction(bot, {"id": "6", "token": "abc",
                                                              "kind": "button", "name": "yes"}))
        self.assertEqual(self.calls[-1][3], {"content": "yes", "private": True})
        await bot.close()

    async def test_missing_author_and_redacted_message(self):
        bot = commands.Bot("!", base_url=self.base, auto_sync=False)
        await bot.login("test-token")
        await bot._handle_gateway("READY", {"me": {"id": "1"}})
        received = []

        @bot.command()
        async def ping(ctx):
            received.append(ctx.author.id)
            await ctx.reply("Pong!")

        try:
            # Inference of sender only for command messages with visible text.
            await bot.process_commands(matador.Message(bot, {"id": "44", "channel_id": "3", "content": "!ping"}))
            self.assertEqual(received, ["5"])
            await bot.process_commands(matador.Message(bot, {"id": "45", "channel_id": "3", "content": "!ping"}))
            self.assertEqual(received, ["5"])
            previous = len(self.calls)
            for data in [
                {"id": "44", "channel_id": "3", "content": None},
                {"id": "44", "channel_id": "3", "content": "!unknown"},
                {"id": "4", "channel_id": "3", "content": "!ping", "author": {"id": "1"}},
                {"id": "4", "channel_id": "3", "content": "!ping", "author": {"id": "8", "bot": True}},
            ]:
                await bot.process_commands(matador.Message(bot, data))
            self.assertEqual(len(self.calls), previous)
            await bot.process_commands(matador.Message(bot, {"id": "4", "channel_id": "3", "content": "!ping",
                                                            "author": {"id": "5", "bot": "false"}}))
            self.assertEqual(received, ["5", "5"])
        finally:
            await bot.close()

    async def test_gateway_message_variants_and_update(self):
        bot = commands.Bot("!", base_url=self.base, auto_sync=False)
        seen = []
        updated = []

        @bot.command()
        async def ping(ctx):
            seen.append(ctx.author.id)

        @bot.listen("message_update")
        async def on_update(message):
            updated.append(message.id)

        try:
            await bot._handle_gateway("READY", {"me": {"id": "1"}})
            for bad in (None, {}, {"id": "?", "channel_id": "3"}):
                await bot._handle_gateway("MESSAGE_CREATE", bad)
            await bot._handle_gateway("message.create", {"message": {
                "id": "4", "channel_id": "3", "content": "!ping", "author_id": "5"}})
            await bot._handle_gateway("MESSAGE_UPDATE", {
                "id": "4", "channel_id": "3", "content": "!ping", "author": {"id": "5"}})
            await asyncio.sleep(0)
            self.assertEqual(seen, ["5"])
            self.assertEqual(updated, ["4"])
            self.assertEqual(bot.gateway_event_counts["MESSAGE_CREATE"], 4)
        finally:
            await bot.close()

    async def test_empty_message_receipts_and_upload(self):
        await self.client.login("test-token")
        self.assertIsNone(await self.client.send_message(3, "empty response"))
        self.assertIsNone(await self.client.edit_message(3, 10, "empty response"))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "example.txt"
            path.write_bytes(b"upload")
            self.assertEqual(await self.client.upload_file(3, path), {"id": "88"})

    async def test_global_sync_and_components(self):
        bot = commands.Bot(base_url=self.base)
        await bot.login("test-token")
        self.assertIsNone(bot.user)
        seen = []

        @bot.slash_command()
        async def global_ping(interaction):
            pass

        @bot.menu("pick")
        async def pick(interaction):
            seen.extend(interaction.values)

        @bot.form("feedback")
        async def feedback(interaction):
            seen.append(interaction.options["message"])

        @bot.autocomplete("search")
        async def suggest(interaction):
            seen.append(interaction.name)

        try:
            await bot.setup_hook()
            self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/apps/9/commands"))
            self.assertEqual(self.calls[-1][4], {})
            for data in [
                {"kind": "menu", "name": "pick", "values": ["one"]},
                {"kind": "form", "name": "feedback", "options": {"message": "hello"}},
                {"kind": "suggest", "name": "search"},
            ]:
                interaction = matador.Interaction(bot, {"id": "6", "token": "abc",
                                                        "channel": {"id": "3"}, **data})
                self.assertEqual(interaction.channel_id, "3")
                self.assertEqual(interaction.channel.id, "3")
                await bot.process_interaction(interaction)
            self.assertEqual(seen, ["one", "hello", "search"])
        finally:
            await bot.close()

    async def test_debug_does_not_log_content_or_tokens(self):
        bot = commands.Bot("!", base_url=self.base, debug=True, auto_sync=False)
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                await bot.login("test-token")
                await bot._handle_gateway("READY", {"me": {"id": "1"}})
                await bot._handle_gateway("MESSAGE_CREATE", {
                    "id": "4", "channel_id": "3", "content": "!private-message-body", "author": {"id": "5"}})
                await bot._handle_gateway("INTERACTION", {
                    "id": "6", "token": "secret-interaction-token", "kind": "chat"})
                await asyncio.sleep(0)
            output = buffer.getvalue()
            self.assertIn("gateway event=MESSAGE_CREATE", output)
            self.assertIn("content_present=True", output)
            self.assertIn("prefix ignored:", output)
            for secret in ("test-token", "private-message-body", "secret-interaction-token"):
                self.assertNotIn(secret, output)
        finally:
            await bot.close()

    async def test_category_named_permissions(self):
        await self.client.login("test-token")
        server = matador.Server(self.client, {"id": "2"})
        role = matador.Role(self.client, {"id": "71", "server_id": "2"})
        category = await server.create_category("private", overwrites=[
            matador.PermissionOverwrite.from_flags(role, view_channels=False)])
        self.assertEqual(self.calls[-1][3]["overwrites"], [
            {"target": "71", "member": False, "allow": "0", "deny": "1024"}])
        await category.set_permissions(role, send_messages=False, view_channels=True)
        self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/channels/12/overwrites/71"))
        self.assertEqual(self.calls[-1][3], {"target": "71", "member": False,
                                             "allow": "1024", "deny": "2048"})
        user = matador.User(self.client, {"id": "5"})
        await category.set_permissions(user, view_channels=True, send_messages=None)
        self.assertTrue(self.calls[-1][3]["member"])
        await category.delete_overwrite(user)
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/channels/12/overwrites/5"))
        await category.rename("renamed")
        self.assertEqual(category.name, "renamed")
        self.assertEqual(self.calls[-1][3], {"name": "renamed"})
        with self.assertRaises(ValueError):
            await category.set_permissions(role, member=True, view_channels=True)

    async def test_role_details(self):
        await self.client.login("test-token")
        server = matador.Server(self.client, {"id": "2"})
        role = await server.create_role("new", permissions=matador.Permissions.VIEW_CHANNELS)
        self.assertEqual(role.permissions, matador.Permissions.VIEW_CHANNELS)
        await role.edit(name="updated", permissions=0, hoist=False, mentionable=True)
        self.assertEqual(self.calls[-1][:2], ("PATCH", "/api/v1/servers/2/roles/71"))
        self.assertEqual(self.calls[-1][3], {"name": "updated", "permissions": "0",
                                             "hoist": False, "mentionable": True})
        self.assertEqual(role.name, "updated")
        self.assertEqual(role.permissions, matador.Permissions.NONE)
        self.assertIs(role.hoist, False)
        self.assertIs(role.mentionable, True)
        await server.edit_role(role, hoist=True)
        self.assertEqual(self.calls[-1][3], {"hoist": True})
        await server.reorder_roles([role, "72"])
        self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/servers/2/roles"))
        self.assertEqual(self.calls[-1][3], ["71", "72"])
        for args in ([], [role, "71"]):
            with self.assertRaises(ValueError):
                await server.reorder_roles(args)
        with self.assertRaises(ValueError):
            await role.edit()
        with self.assertRaises(TypeError):
            await role.edit(mentionable=1)
        with self.assertRaises(ValueError):
            await role.edit(permissions=-1)
        with self.assertRaises(ValueError):
            await self.client.edit_role("3", role, name="wrong server")

    async def test_experimental_channel_and_message_apis(self):
        await self.client.login("test-token")
        server = matador.Server(self.client, {"id": "2"})
        parent = await server.create_category("tests")
        self.assertEqual(parent.kind, "category")
        self.assertEqual(parent.id, "12")
        self.assertEqual(self.calls[-1][3], {"name": "tests", "kind": "category"})
        self.assertEqual(server.categories, [parent])
        child = await server.create_text_channel("child", category=parent)
        self.assertEqual(child.parent_id, parent.id)
        self.assertIs(child.category, parent)
        self.assertEqual(self.calls[-1][3], {"name": "child", "parent_id": "12", "kind": "text"})
        await child.set_topic("test")
        self.assertEqual(self.calls[-1][:2], ("PATCH", "/api/v1/channels/13"))
        await child.set_overwrite(matador.PermissionOverwrite(2, allow=4))
        self.assertEqual(self.calls[-1][3], {"target": "2", "member": False, "allow": "4", "deny": "0"})
        await child.delete_overwrite(2)
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/channels/13/overwrites/2"))
        page = await child.history(before=30)
        self.assertEqual(self.calls[-1][4], {"before": "30"})
        self.assertEqual(page[0].content, "hello")
        with self.assertRaises(ValueError):
            await child.history(before=30, after=20)
        await child.trigger_typing()
        self.assertEqual(self.calls[-1][:2], ("POST", "/api/v1/channels/13/typing"))
        message = page[0]
        await message.pin()
        self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/channels/13/pins/22"))
        self.assertEqual((await child.pins())[0].id, "22")
        await message.unpin()
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/channels/13/pins/22"))
        await message.add_reaction("👍")
        self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/channels/13/messages/22/reactions/👍"))
        await message.remove_reaction("👍")
        self.assertEqual(self.calls[-1][0], "DELETE")
        with self.assertRaises(ValueError):
            await message.add_reaction("..")
        await message.delete()
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/channels/13/messages/22"))
        await child.delete()
        self.assertIsNone(self.client.get_channel("13"))

    async def test_experimental_role_and_moderation_apis(self):
        await self.client.login("test-token")
        server = matador.Server(self.client, {"id": "2"})
        role = await server.create_role("Test", permissions=2**64-1)
        self.assertEqual(role.id, "71")
        self.assertEqual(role.server_id, "2")
        self.assertEqual(self.calls[-1][3], {"name": "Test", "permissions": str(2**64-1)})
        await server.add_role(5, role)
        self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/servers/2/members/5/roles/71"))
        await server.remove_role(5, role)
        self.assertEqual(self.calls[-1][0], "DELETE")
        await server.rename_role(role, "Renamed")
        self.assertEqual(self.calls[-1][3], {"name": "Renamed"})
        await server.kick(5)
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/servers/2/members/5"))
        await server.ban(5)
        self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/servers/2/bans/5"))
        self.assertEqual(self.calls[-1][3], {})
        await server.unban(5)
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/servers/2/bans/5"))
        await server.delete_role(role)
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/servers/2/roles/71"))

    async def test_member_nickname_and_timeout(self):
        await self.client.login("test-token")
        server = matador.Server(self.client, {"id": "2"})
        member = await server.fetch_member(5)
        self.assertEqual(member.server_id, "2")
        self.assertIsNone(member.nick)
        self.assertIsNone(member.timeout_until)
        path = "/api/v1/servers/2/members/5"
        await server.change_nickname(member, "New nickname")
        self.assertEqual(self.calls[-1][:2], ("PATCH", path))
        self.assertEqual(self.calls[-1][3], {"nick": "New nickname"})
        await member.change_nickname(None)
        self.assertEqual(self.calls[-1][3], {"nick": ""})
        await server.timeout(member, 1)
        self.assertEqual(self.calls[-1][3], {"quiet": 1})
        await member.timeout(40320)
        self.assertEqual(self.calls[-1][3], {"quiet": 40320})
        await member.clear_timeout()
        self.assertEqual(self.calls[-1][3], {"quiet": 0})
        await server.clear_timeout(member)
        self.assertEqual(self.calls[-1][3], {"quiet": 0})
        member.raw.update(nick="New nickname", quiet=1700000060)
        self.assertEqual(member.nick, "New nickname")
        self.assertEqual(member.timeout_until, 1700000060)
        before = len(self.calls)
        for value in (-1, 40321):
            with self.assertRaises(ValueError):
                await member.timeout(value)
        for value in (True, 1.5, "1"):
            with self.assertRaises(TypeError):
                await member.timeout(value)
        with self.assertRaises(TypeError):
            await member.change_nickname(1)
        with self.assertRaises(ValueError):
            await matador.Member(self.client, {"id": "5"}).kick()
        self.assertEqual(len(self.calls), before)
        await member.ban()
        self.assertEqual(self.calls[-1][:2], ("PUT", "/api/v1/servers/2/bans/5"))
        self.assertEqual(self.calls[-1][3], {})
        await member.unban()
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/api/v1/servers/2/bans/5"))
        await member.kick()
        self.assertEqual(self.calls[-1][:2], ("DELETE", path))
