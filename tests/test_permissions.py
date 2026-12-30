"""Tests using the confirmed READY/SERVER_UPDATE/MEMBER_UPDATE wire shapes."""
import asyncio
import copy
import unittest
from unittest.mock import AsyncMock

import matador
from matador.ext import commands
from matador.ext.commands import _checks

P = matador.Permissions


def server(guild="100", owner="200", channel="500", mask="1"):
    return {
        "id": guild, "owner_id": owner, "name": "Test",
        "roles": [
            {"id": "701" if guild == "100" else "801", "permissions": mask, "position": 3},
            {"id": "702" if guild == "100" else "802", "permissions": str(int(P.BAN_MEMBERS)), "position": 2},
            {"id": guild, "permissions": str(int(P.VIEW_CHANNELS)), "position": 0},
        ],
        "channels": [{"id": channel, "server_id": guild, "kind": "text", "overwrites": []}],
        "members": [{"user": {"id": owner, "bot": False}, "roles": []},
                    {"user": {"id": "201", "bot": False}, "roles": ["701"] if guild == "100" else []}],
    }


class PermissionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = commands.Bot(command_prefix="!")
        self.first = server()
        self.second = server("101", "202", "501")
        await self.bot._handle_gateway("READY", {"me": {"id": "999", "bot": True},
                                               "servers": [self.first, self.second]})
        self.assignments = {("100", "201"): ["701"], ("100", "203"): ["702"],
                            ("100", "999"): ["701"]}
        async def get(guild, uid):
            return matador.Member(self.bot, {"user": {"id": uid, "bot": uid == "999"},
                                             "roles": self.assignments.get((guild, uid), []),
                                             "server_id": guild})
        self.bot.fetch_member = AsyncMock(side_effect=get)

    async def asyncTearDown(self):
        await self.bot.close()

    def msg(self, uid="201", cid="500", guild="100"):
        return matador.Message(self.bot, {"id": "1", "channel_id": cid, "server_id": guild,
                                          "author": {"id": uid, "bot": False}, "content": "!admin"})

    def interaction(self, uid="201", cid="500", guild="100"):
        return matador.Interaction(self.bot, {"id": "1", "token": "fake", "kind": "chat",
                                           "name": "admin", "channel_id": cid, "server_id": guild,
                                           "user": {"id": uid, "bot": False}})

    async def test_owner_admin_and_role_union(self):
        owner = await self.bot.fetch_member_permissions("100", "200")
        admin = await self.bot.get_server("100").fetch_member_permissions("201")
        mod = await self.bot.fetch_member_permissions("100", "203")
        self.assertTrue(owner.is_owner and owner.is_administrator and owner.has(P.MANAGE_ROLES))
        self.assertTrue(admin.is_administrator and not admin.is_owner and admin.has(P.MANAGE_SERVER))
        self.assertTrue(admin.permissions.contains(P.VIEW_CHANNELS | P.ADMINISTRATOR))
        self.assertTrue(mod.has(P.BAN_MEMBERS))
        self.assertFalse(mod.has(P.KICK_MEMBERS))
        self.assertFalse(mod.is_administrator)
        self.assertFalse(admin.has(1 << 63))
        self.assertTrue(admin.outranks(mod))
        self.assertFalse(mod.outranks(admin))
        self.assertFalse(admin.outranks(owner))
        self.assertFalse(admin.outranks(admin))
        self.assertFalse(admin.outranks(await self.bot.fetch_member_permissions("101", "201")))

    async def test_public_raw_mutation_does_not_grant(self):
        self.bot.get_server("100").raw["roles"][1]["permissions"] = "1"
        self.bot.get_server("100").raw["owner_id"] = "203"
        result = await self.bot.fetch_member_permissions("100", "203")
        self.assertFalse(result.is_administrator)

    async def test_server_update_refreshes_before_raw_listener_and_keeps_members(self):
        observed = []
        async def updated(before, after):
            observed.append((before.get_role("701").permissions, after.get_role("701").permissions))
        self.bot.add_listener(updated, "server_updated")
        data = server(mask="0")
        data["members"] = []
        seen = []
        def check(kind, raw):
            if kind == "SERVER_UPDATE":
                seen.append(self.bot.get_role("100", "701").permissions)
                return True
            return False
        waiter = asyncio.create_task(self.bot.wait_for("raw_event", check=check, timeout=1))
        await asyncio.sleep(0)
        await self.bot._handle_gateway("SERVER_UPDATE", data)
        await waiter
        await asyncio.sleep(0)
        self.assertEqual(seen, [P.NONE])
        self.assertEqual(observed, [(P.ADMINISTRATOR, P.NONE)])
        self.assertIsNotNone(self.bot.get_member("100", "201"))
        self.assertFalse((await self.bot.fetch_member_permissions("100", "201")).is_administrator)

    async def test_member_update_and_fresh_rest(self):
        self.assignments[("100", "201")] = []
        received = []
        async def handler(member):
            received.append((member.id, member.server_id, member.roles))
        self.bot.add_listener(handler, "member_updated")
        await self.bot._handle_gateway("MEMBER_UPDATE", {"server_id": "100", "member": {
            "user": {"id": "201", "bot": False}, "roles": []}})
        await asyncio.sleep(0)
        self.assertEqual(received, [("201", "100", [])])
        self.assertEqual(self.bot.get_member("100", "201").roles, [])
        self.assertFalse((await self.bot.fetch_member_permissions("100", "201")).is_administrator)
        self.bot.fetch_member.assert_awaited_once_with("100", "201")

    async def test_role_update_during_member_fetch_retries(self):
        fetch = self.bot.fetch_member.side_effect
        calls = 0
        async def raced(guild, uid):
            nonlocal calls
            calls += 1
            member = await fetch(guild, uid)
            if calls == 1:
                await self.bot._handle_gateway("SERVER_UPDATE", server(mask="0"))
            return member
        self.bot.fetch_member.side_effect = raced
        result = await self.bot.fetch_member_permissions("100", "201")
        self.assertFalse(result.is_administrator)
        self.assertEqual(calls, 2)

    async def test_member_update_race_retries_fresh_membership(self):
        fetch = self.bot.fetch_member.side_effect
        calls = 0
        async def raced(guild, uid):
            nonlocal calls
            calls += 1
            member = await fetch(guild, uid)
            if calls == 1:
                self.assignments[(guild, uid)] = []
                await self.bot._handle_gateway("MEMBER_UPDATE", {"server_id": guild, "member": {
                    "user": {"id": uid, "bot": False}, "roles": []}})
            return member
        self.bot.fetch_member.side_effect = raced
        self.assertFalse((await self.bot.fetch_member_permissions("100", "201")).is_administrator)
        self.assertEqual(calls, 2)

    async def test_malformed_and_missing_evidence(self):
        for malformed in ({"id": "100"}, {**server(), "roles": []},
                          {**server(), "roles": [{"id": "100", "position": 0, "permissions": True}]}):
            await self.bot._handle_gateway("SERVER_UPDATE", malformed)
            with self.assertRaises(matador.PermissionUnavailable):
                await self.bot.fetch_member_permissions("100", "201")
            # Another server's evidence is intentionally unaffected.
            await self.bot.fetch_member_permissions("101", "201")
            await self.bot._handle_gateway("SERVER_UPDATE", server())
        self.assignments[("100", "201")] = ["unknown"]
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201")
        self.assignments[("100", "201")] = ["701"]
        self.bot.fetch_member.side_effect = matador.Forbidden(403, None, "denied")
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201")

    async def test_missing_or_mismatched_member_identity(self):
        rows = [{"user": {"id": "999", "bot": False}, "roles": ["701"], "server_id": "100"},
                {"user": {"id": "201"}, "roles": ["701"], "server_id": "100"},
                {"user": {"id": "201", "bot": False}, "roles": ["701"], "server_id": "101"},
                {"user": {"id": "201", "bot": False}, "server_id": "100"},
                {"id": "201", "bot": False, "roles": ["701"], "server_id": "100"}]
        self.bot.fetch_member.side_effect = None
        for raw in rows:
            self.bot.fetch_member.return_value = matador.Member(self.bot, raw)
            with self.assertRaises(matador.PermissionUnavailable):
                await self.bot.fetch_member_permissions("100", "201")

    async def test_channel_scope_event_create_delete(self):
        self.assertIsNone(self.bot.get_server_for_channel("501", server="100"))
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201", channel="501")
        await self.bot._handle_gateway("CHANNEL_CREATE", {"id": "502", "server_id": "100",
                                                          "kind": "text", "overwrites": []})
        self.assertEqual(self.bot.get_server_for_channel("502").id, "100")
        self.assertTrue((await self.bot.fetch_actor_permissions("502", "201")).is_administrator)
        await self.bot._handle_gateway("CHANNEL_DELETE", {"id": "502", "server_id": "100"})
        self.assertIsNone(self.bot.get_channel("502"))
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_actor_permissions("502", "201")

    async def test_disconnect_and_unknown_role_event(self):
        await self.bot._handle_gateway("ROLE_UPDATE", {"server_id": "100", "id": "701"})
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201")
        await self.bot._handle_gateway("SERVER_UPDATE", server())
        self.bot._ready.clear()
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201")

    async def test_role_mutation_without_gateway_confirmation_denies(self):
        self.bot.request = AsyncMock(return_value=None)
        await self.bot.edit_role("100", "701", permissions=0)
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201")
        await self.bot._handle_gateway("SERVER_UPDATE", server(mask="0"))
        self.assertFalse((await self.bot.fetch_member_permissions("100", "201")).is_administrator)

    async def test_pending_role_write_and_matching_event(self):
        started, finish = asyncio.Event(), asyncio.Event()
        async def write(*args, **kwargs):
            started.set()
            await finish.wait()
        self.bot.request = AsyncMock(side_effect=write)
        task = asyncio.create_task(self.bot.edit_role("100", "701", permissions=0))
        await started.wait()
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201")
        await self.bot._handle_gateway("SERVER_UPDATE", server(mask="0"))
        finish.set()
        await task
        self.assertFalse((await self.bot.fetch_member_permissions("100", "201")).is_administrator)

    async def test_decorators_shared_prefix_slash_component(self):
        @commands.is_administrator()
        async def callback(ctx):
            pass
        @commands.has_permissions(ban_members=True)
        async def ban_only(ctx):
            pass
        @commands.is_server_owner()
        async def owner_only(ctx):
            pass
        @commands.has_bot_permissions(manage_server=True)
        async def bot_only(ctx):
            pass
        ctx = commands.Context(self.bot, self.msg(), commands.Command("admin", callback))
        await _checks(callback, ctx)
        await _checks(callback, self.interaction())
        await _checks(ban_only, self.interaction("203"))
        await _checks(owner_only, self.interaction("200"))
        await _checks(bot_only, self.interaction("203"))
        for interaction in (self.interaction("203"), self.interaction("999"),
                            self.interaction(cid="501"), self.interaction(guild="101")):
            with self.assertRaises(commands.CheckFailure):
                await _checks(callback, interaction)
        with self.assertRaises(commands.CheckFailure):
            await _checks(owner_only, self.interaction())
        with self.assertRaises(ValueError):
            commands.has_permissions(administrator=False)
        with self.assertRaises(ValueError):
            commands.has_permissions()

    async def test_bot_permission_check_does_not_grant_user(self):
        @commands.has_permissions(manage_server=True)
        async def callback(ctx):
            pass
        with self.assertRaises(commands.CheckFailure):
            await _checks(callback, self.interaction("203"))

    async def test_actual_member_fetch_identity_mismatch(self):
        del self.bot.fetch_member
        self.bot.request = AsyncMock(return_value={"user": {"id": "777", "bot": False}, "roles": []})
        with self.assertRaises(matador.InvalidData):
            await self.bot.fetch_member("100", "201")

    async def test_ready_resets_old_members_and_roles(self):
        await self.bot._handle_gateway("READY", {"me": {"id":"999"}, "servers": [self.second]})
        self.assertIsNone(self.bot.get_server("100"))
        self.assertIsNone(self.bot.get_member("100", "201"))
        with self.assertRaises(matador.PermissionUnavailable):
            await self.bot.fetch_member_permissions("100", "201")
