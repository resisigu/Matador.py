import asyncio
import hashlib
import hmac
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
                    "user": {"id": "1", "name": "Bot", "bot": True},
                    "servers": [{"id": "2", "name": "Test",
                                 "channels": [{"id": "3", "name": "general"}]}],
                }})
                await ws.send_json({"t": "MESSAGE_CREATE", "d": {
                    "id": "4", "channel_id": "3", "content": '!add 2 3',
                    "author": {"id": "5", "name": "Tester"},
                }})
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
                return web.json_response({"id": "1", "name": "Bot", "app_id": "9"})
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
                return web.json_response({"id": "13", "name": body["name"]})
            if "/members/" in path:
                return web.json_response({"user": {"id": "5", "name": "Tester"}, "roles": ["7"]})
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
        ready, prefix, slash, unknown = [asyncio.Event() for _ in range(4)]
        errors = []

        @bot.event
        async def on_ready():
            self.assertEqual(bot.user.id, "1")
            self.assertTrue(bot.is_ready())
            self.assertEqual(bot.get_channel(3).name, "general")
            ready.set()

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
            await asyncio.wait_for(asyncio.gather(ready.wait(), prefix.wait(), slash.wait(), unknown.wait()), 3)
            self.assertEqual(errors, [])
            sync = next(c for c in self.calls if c[1].endswith("/commands"))
            self.assertEqual(sync[4], {"server": "2"})
            self.assertEqual(sync[3][0]["options"][0]["kind"], "text")
            self.assertEqual(sync[3][0]["options"][0]["required"], True)
            self.assertTrue(any(c[3] == {"content": "5", "reply_to": "4"} for c in self.calls))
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
