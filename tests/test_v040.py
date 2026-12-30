"""Regression tests for the 0.4 authorization and compatibility surface."""
import asyncio
import unittest
from unittest.mock import AsyncMock

import matador
from matador.ext import commands, tasks


def server(roles=True):
    return {"id": "100", "owner_id": "200", "roles": [
        {"id": "100", "permissions": "0", "position": 0},
        {"id": "701", "permissions": "1", "position": 2},
        {"id": "702", "permissions": "0", "position": 1}
    ] if roles else [], "channels": [
        {"id": "500", "server_id": "100", "kind": "text", "overwrites": []}
    ]}


class Version040Test(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = commands.Bot(auto_sync=False, app_id="900")
        await self.bot._handle_gateway("READY", {"me": {"id": "999", "bot": True}, "servers": [server()]})
        self.bot.fetch_member = AsyncMock(side_effect=lambda g, u: matador.Member(self.bot, {
            "server_id": g, "user": {"id": u, "bot": False}, "roles": ["701"] if u == "201" else []
        }))

    async def asyncTearDown(self):
        await self.bot.close()

    def actor(self, uid):
        return matador.User(self.bot, {"id": uid, "bot": False})

    async def test_owner_independent_of_role_table_and_member_endpoint(self):
        self.bot.fetch_member.side_effect = matador.Forbidden(403, None, "members disabled")
        await self.bot._handle_gateway("SERVER_UPDATE", server(False))
        self.assertTrue((await self.bot.fetch_actor_permissions("500", self.actor("200"))).is_owner)
        for uid in ("201", "202"):
            with self.assertRaises(matador.PermissionUnavailable):
                await self.bot.fetch_actor_permissions("500", self.actor(uid))
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_actor_permissions("500", self.actor("200"), server="101")
        await self.bot._handle_gateway("SERVER_UPDATE", {**server(False), "owner_id": "202"})
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_actor_permissions("500", self.actor("200"))

    async def test_admin_live_role_revocation_and_invalid_data(self):
        self.assertTrue((await self.bot.fetch_actor_permissions("500", self.actor("201"))).is_administrator)
        await self.bot._handle_gateway("ROLE_UPDATE", {"server_id": "100", "id": "701"})
        self.assertIsNotNone(self.bot.get_server_for_channel("500"))
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_actor_permissions("500", self.actor("201"))
        await self.bot._handle_gateway("SERVER_UPDATE", server())
        self.assertTrue((await self.bot.fetch_actor_permissions("500", self.actor("201"))).is_administrator)

    async def test_self_role_immutable_overwrites(self):
        self.assertTrue(self.bot.is_safe_self_role("100", "702"))
        self.assertFalse(self.bot.is_safe_self_role("100", "701"))
        row = server()
        row["channels"][0]["overwrites"] = [{"target":"702", "member":False, "allow":"1024", "deny":"0"}]
        await self.bot._handle_gateway("SERVER_UPDATE", row)
        self.bot.get_channel("500").raw["overwrites"] = []
        self.assertFalse(self.bot.is_safe_self_role("100", "702"))

    async def test_resource_routes(self):
        self.bot.request = AsyncMock(return_value=[])
        await self.bot.get_guild("100").audit_logs()
        self.bot.request.assert_awaited_with("GET", "/api/v1/servers/100/audit")
        await self.bot.fetch_commands(server_id="100")
        self.bot.request.assert_awaited_with("GET", "/api/v1/apps/900/commands", params={"server":"100"})
        await self.bot.delete_command("200", server_id="100")
        self.bot.request.assert_awaited_with("DELETE", "/api/v1/apps/900/commands/200", params={"server":"100"})
        self.bot.request.return_value = {"id":"600","parent_id":"500","server_id":"100","kind":"thread"}
        thread = await self.bot.get_channel("500").create_thread(name="test", content="hello")
        self.assertIsInstance(thread, matador.Thread)
        self.bot.request.assert_awaited_with("POST", "/api/v1/channels/500/threads", json={"name":"test","first":{"content":"hello"}})
        await thread.delete()
        self.bot.request.assert_awaited_with("DELETE", "/api/v1/threads/600")

    async def test_discord_style_embed_and_interaction(self):
        from matador.ui import message_payload
        embed = matador.Embed(title="Hello", description="World", color=0x123456)
        embed.add_field(name="a", value="b")
        self.assertEqual(message_payload(embed=embed)["cards"][0]["color"], "#123456")
        self.assertEqual(message_payload(embed=embed)["cards"][0]["text"], "World")
        self.assertIs(matador.Guild, matador.Server)
        self.assertEqual(self.bot.guilds[0].id, "100")
        self.bot.http.request = AsyncMock(return_value=None)
        interaction = matador.Interaction(self.bot, {"id":"1", "token":"mock", "kind":"chat"})
        await interaction.response.send_message("hi", ephemeral=True)
        self.assertTrue(interaction.response.is_done())
        self.assertTrue(self.bot.http.request.await_args.kwargs["json"]["private"])

    async def test_cog_and_tree_and_task(self):
        calls = []
        class Demo(commands.Cog):
            @commands.command(aliases=["hi"])
            async def hello(self, ctx):
                calls.append(ctx.author.id)
            @commands.Cog.listener()
            async def on_ready(self):
                calls.append("ready")
        await self.bot.add_cog(Demo())
        self.assertIs(self.bot.get_command("hi"), self.bot.get_command("hello"))
        msg = matador.Message(self.bot, {"id":"1","channel_id":"500","author":{"id":"200","bot":False},"content":"!hi"})
        await self.bot.process_commands(msg)
        self.assertEqual(calls, ["200"])
        await self.bot.remove_cog("Demo")
        self.assertIsNone(self.bot.get_command("hi"))
        @self.bot.tree.command(description="hello")
        async def hello(interaction):
            pass
        self.assertEqual(self.bot.tree.get_commands()[0].about, "hello")
        @tasks.loop(seconds=.001, count=2)
        async def periodic():
            calls.append("tick")
        await periodic.start()
        self.assertEqual(calls[-2:], ["tick","tick"])

    async def test_experimental_resource_contracts(self):
        request = self.bot.request = AsyncMock(return_value=None)
        calls = [
            (self.bot.rename_server("100","Name"), "PATCH", "/api/v1/servers/100"),
            (self.bot.create_custom_emoji("100", name="x", picture="u-x"), "POST", "/api/v1/servers/100/emoji"),
            (self.bot.delete_custom_emoji("100","200"), "DELETE", "/api/v1/servers/100/emoji/200"),
            (self.bot.create_scheduled_event("100", {"name":"event"}), "POST", "/api/v1/servers/100/events"),
            (self.bot.edit_scheduled_event("100","200", {"name":"event"}), "PUT", "/api/v1/servers/100/events/200"),
            (self.bot.delete_scheduled_event("100","200"), "DELETE", "/api/v1/servers/100/events/200"),
            (self.bot.set_event_attendance("100","200"), "PUT", "/api/v1/servers/100/events/200/going"),
            (self.bot.forward_message("500","200", ["501"]), "POST", "/api/v1/channels/500/messages/200/forward"),
            (self.bot.vote("500","200",[0,1]), "PUT", "/api/v1/channels/500/messages/200/votes"),
            (self.bot.publish_message("500","200"), "POST", "/api/v1/channels/500/messages/200/publish"),
            (self.bot.follow_channel("500","501"), "POST", "/api/v1/channels/500/follow"),
            (self.bot.report_message("500","200","test"), "POST", "/api/v1/channels/500/messages/200/report"),
            (self.bot.close_report("100","200"), "DELETE", "/api/v1/servers/100/reports/200"),
            (self.bot.open_dm("200"), "POST", "/api/v1/dms"),
            (self.bot.set_dm_recipient("500","200"), "PUT", "/api/v1/dms/500/users/200"),
            (self.bot.leave_dm("500"), "DELETE", "/api/v1/dms/500"),
            (self.bot.move_voice_member("500","200","501"), "PATCH", "/api/v1/channels/500/voice/200"),
            (self.bot.set_voice_speaker("500","200",speaker=True), "PATCH", "/api/v1/channels/500/voice/200"),
            (self.bot.disconnect_voice_member("500","200"), "DELETE", "/api/v1/channels/500/voice/200"),
            (self.bot.edit_profile(name="Bot"), "PATCH", "/api/v1/me"),
            (self.bot.upload_media(b"data",content_type="image/png"), "POST", "/api/v1/media"),
            (self.bot.fetch_post("200"), "GET", "/api/v1/posts/200"),
            (self.bot.fetch_post_likes("200"), "GET", "/api/v1/posts/200/likes"),
            (self.bot.reorder_channels("100", [{"id":"500","parent_id":None}]), "PUT", "/api/v1/servers/100/channels"),
        ]
        for coro, method, path in calls:
            await coro
            self.assertEqual(request.await_args.args, (method,path))
        with self.assertRaises(ValueError):
            await self.bot.reorder_channels("100",[{"id":"500","parent_id":"500"}])
        with self.assertRaises(ValueError):
            await self.bot.vote("500","200",[0,0])

    async def test_overwrite_and_permission_aliases(self):
        p = matador.Permissions.from_flags(manage_guild=True, administrator=True)
        self.assertTrue(p.manage_guild and p.administrator)
        self.assertFalse(p.manage_messages)
        self.bot.request = AsyncMock(return_value={"id":"600","server_id":"100"})
        role = self.bot.get_server("100").default_role
        await self.bot.create_channel("100","private",overwrites={role:matador.PermissionOverwrite(send_messages=False)})
        self.assertEqual(self.bot.request.await_args.kwargs["json"]["overwrites"],[
            {"target":"100","member":False,"allow":"0","deny":str(int(matador.Permissions.SEND_MESSAGES))}])
        await self.bot.get_channel("500").set_permissions(role, overwrite=None)
        self.bot.request.assert_awaited_with("DELETE","/api/v1/channels/500/overwrites/100")
