# Matador.py API guide

This is an independent SDK based on the public [Matador documentation](https://matador.chat/developers/docs), checked 2026-12-29 JST. The public docs contain protocol examples, but not a complete response or events schema. Version 0.4.0 is an unreleased development version. See [0.4 API inventory](v040.md). It is not a drop-in replacement for discord.py. Some APIs remain experimental.

## Full bot example

See [`tests/live_bot.py`](../tests/live_bot.py) for a real bot starting point (public commands, error handling, components, and explicitly authorized management commands). [The setup guide](../tests/README.md) describes environment variables and usage. For API audits, use the separate [`tests/live_audit.py`](../tests/live_audit.py) probe runner.

## Instantiate a client

```python
client = matador.Client(base_url="https://matador.chat", app_id="123")
```

Arguments: `base_url` defaults to `MATADOR_URL` or the public origin; `app_id` defaults to `MATADOR_APP_ID`; `shard_id=0`, `shard_count=1`; `timeout=30` seconds, `max_rate_retries=5`, and an optional preexisting aiohttp session (the caller owns it). Use `debug=True` or `MATADOR_DEBUG=1` for structural gateway/command diagnostics.
An HTTP URL is permitted only for local development. Do not send real credentials to an untrusted alternate origin.

`await client.login(token)` authenticates and returns the raw response from `GET /api/v1/bot`.
`await client.start(token)` also invokes `setup_hook()`, connects, and closes resources when finished.
`client.run(token)` is the synchronous entry point.
Use a new client after closing; `await client.close()` cancels active handlers and waiters.

### Events

| Handler | Arguments |
|---|---|
| `on_ready` | none; called again after reconnect |
| `on_message`, `on_message_create`, `on_message_update` | `Message` |
| `on_interaction` | `Interaction` |
| `on_raw_event` | original event type and payload |
| `on_error` | event name and exception |
| other named events | original payload (lowercase gateway type) |

Callbacks run concurrently; do not assume async handlers complete in order. Register multiple handlers using `@client.listen("message")` or `client.add_listener(func, "message")`.
`await client.wait_for("message", check=lambda m: m.channel_id == "123", timeout=30)` waits for a future event. Checks must be synchronous.
`client.ready_data` and `client.profile` retain raw data. User, server, member and channel caches are replaced on READY and updated for the verified server/member/channel events below. The caches remain best-effort for undocumented events; authorization uses a separate validated gateway snapshot and a fresh member GET, not cached member models.
Message content, member data and presence require their corresponding settings in the portal; the SDK does not invent Discord-style intents or permission flags. The gateway uses the documented Bot authorization and t/d envelope, with READY before activity. `gateway_event_counts` reports received event types. Prefix commands run only on message creation, never on edits. If a visible command has no author ID, the SDK attempts one documented message lookup; without a verified sender it will not execute. It does not retrieve redacted content. The READY.me and GET /bot ID handling also accommodates the shapes used in the independent Torero SDK fixtures; these are not real-service captures.

Sharding: one client represents one shard. For four processes use shard_count=4 and shard_id 0 through 3. DMs go to shard 0 per the official docs. Auto-sync occurs on shard 0 only when commands are defined; coordinate deployments yourself.

## Messages, channels and members

```python
channel = client.get_channel("123")  # cached, may be None
message = await client.send_message("123", "Hello", previews=False)
if message is not None:  # some successful writes have no response body
    await message.reply("Reply")
    await message.edit("Changed", cards=[])
    message = await client.fetch_message("123", message.id)

member = await client.fetch_member("456", "789")
channel = await client.create_channel(
    "456", "ticket", kind="text", topic="Help",
    overwrites=[
        matador.PermissionOverwrite("456", member=False, deny=1024),
        matador.PermissionOverwrite("789", member=True, allow=1024),
    ],
)
```

Permission values are Matador's masks and decimal strings on the wire. Verify the applicable masks and bot permission settings before deploying.
Message sends and edits return a Message when the response contains a message object, or None on an empty successful response. The SDK honors the documented partial message edit behavior (omitted fields stay and empty lists clear). Supply `files=[file_id, ...]` as the **complete** file list when editing. Omitted file IDs are removed by Matador.
`await client.upload_file(channel_id, "/path/file.png")` uses an **experimental** raw binary body. The docs identify the upload route and name query but not the body or response schema. A small text file upload and attachment message were verified with a live Bot token on 2026-12-30 JST; other file types and limits are not fully verified. You can call `client.request()` with the confirmed encoding instead.

Models expose `id` as a string and preserve `raw` as a dict. A user can be absent or partially populated; use `message.author` checks. For an unrecognized HTTP response wrapper, `client.request()` returns the original JSON without model conversion.

## Server permissions and live events (0.4.0)

The following methods resolve a current server-role snapshot:

```python
p = await client.fetch_member_permissions(server_id, user_id)
p = await server.fetch_member_permissions(user_id)
p = await member.fetch_permissions()        # uses member.server_id
p = await ctx.fetch_permissions()           # prefix command
p = await interaction.fetch_permissions()   # slash/component
```

`MemberPermissions` is immutable. It exposes `server_id`, `user_id`,
`owner_id`, `role_ids`, `permissions` (raw union), `top_role_position`,
`bot`, `is_owner`, `is_administrator`, `has(mask)`, and
`outranks(other)`. `outranks` only compares server-role positions, refusing
same-user, cross-server, owner-target and equal-rank comparisons; it does not
grant a permission. The owner is above other members. Check permission flags
and rank separately, and let Matador validate the final action.

```python
from matador.ext import commands
from matador import Permissions as P

@bot.command()
@commands.has_permissions(P.BAN_MEMBERS)
@commands.has_bot_permissions(ban_members=True)
async def moderation_example(ctx: commands.Context):
    await ctx.reply("User and bot have the server-level ban permission")
```

Use `@commands.is_administrator()`, `@commands.is_server_owner()`,
`@commands.has_permissions(manage_server=True)`, or
`@commands.has_bot_permissions(manage_roles=True)` with the same command
framework for prefix, slash and component callbacks. Multiple flags require
all flags. No flags or false-valued requirements are rejected instead of
creating a permissive check. Human command checks reject bot identities.
`PermissionUnavailable` indicates unavailable permission evidence; decorators
convert it to `CheckFailure`. For long-running interactions, defer promptly
then call `interaction.fetch_permissions()` before the action.

`client.get_server_for_channel(channel_id, server=claimed_server_id)`
validates the channel/server association using the gateway snapshot.
Passing `channel=channel_id` to a permission fetch checks server scope only,
not effective visibility or send rights.

### Gateway cache behavior

| Wire event | Cache update | Additional typed event |
|---|---|---|
| READY | Replace servers, roles, channels and available members | ready |
| SERVER_UPDATE | Full server role/channel snapshot; empty members are not a roster | server_updated(before, after) |
| MEMBER_UPDATE | Nested member and server ID; update cached member | member_updated(member) |
| CHANNEL_CREATE | Full channel record | channel_created(channel) |
| CHANNEL_DELETE | Server/channel ID pair; remove channel | channel_deleted(channel) |

The existing raw callbacks (`on_raw_event(kind, data)`, `on_server_update(data)`,
etc.) retain their signatures and run after the synchronous cache update.
Use `server.owner_id`, `server.roles`, `server.get_role(role_id)`,
`server.get_member(user_id)` or client equivalents for inspection. Public model
`raw` mutations cannot grant permission through the validated resolver.
`channel.permission_overwrites` exposes explicit overwrites or None if missing.
Channel name/overwrite updates observed in the live test came through SERVER_UPDATE.

### Safety and limitations

- GET member (Bot auth) returns a nested user and assigned role ID list.
  GET server/role list returned HTTP 405. The SDK therefore relies on
  validated live gateway role definitions and makes a fresh GET member on
  each permission resolution. Missing fields, unknown roles, wrong identities,
  HTTP errors, disconnect or repeated races deny authorization.
- During SDK-initiated role mutations, checks fail closed until the write is
  complete and its matching gateway snapshot has been observed. If the
  snapshot cannot be confirmed, wait for a full update or reconnect.
- There is no verified gateway sequence/replay contract or atomic
  user-authorized moderation transaction. A permission result may change
  before a later API request; recheck immediately before sensitive writes.
- The role mask and Administrator bit were checked on a real test server.
  Channel/category overwrite precedence, inheritance, endpoint-specific
  constraints and role management of other servers are not inferred.
  `has()` is server-level authorization only; unknown bits are not
  implicitly granted by administrator status.

## Experimental community API helpers (0.3.0)

These routes and wire values are informed by the independent [Torero 1.9.1 SDK](https://docs.rs/torero/1.9.1/torero/). Category creation and nesting were observed in Matador's web UI; the Python helpers have been checked against a mock server, and category, role and moderation operations have also been verified using a live Bot token in a test server. A web-user operation does not establish that Bot credentials may perform it. Use a dedicated test server first, and respect the bot's permissions. Do not use account/session tokens with this library.

```python
server = bot.get_server("123")
if server is not None:
    category = await server.create_category("Support")
    channel = await server.create_text_channel("tickets", category=category)
    await channel.set_topic("Support tickets")
    role = await server.create_role("Support", permissions=0)
    await server.add_role("456", role)
```

- `ChannelKind`: text, voice, category, announcement, forum, stage. Use `create_channel(name, kind=matador.ChannelKind.forum)` on a Server for other kinds. Category IDs can be used as `parent_id`. `channel.category` and `server.categories` rely on the local cache.
- Channel operations: `set_topic(topic)`, `delete()`, `set_overwrite(PermissionOverwrite(...))`, `delete_overwrite(target)`. Category/channel rename is supported by `rename(name)`; channel reorder is not implemented.
- Role operations: `server.create_role(name, permissions=0)`, `rename_role(role, name)`, `delete_role(role)`, `add_role(person, role)`, `remove_role(person, role)`. Also `role.edit(...)`, `server.edit_role(role, ...)`, and `server.reorder_roles(roles)`. Permission masks are Matador's unsigned 64-bit values.
- Moderation: `server.kick(person)`, `ban(person)`, `unban(person)`, `change_nickname(person, nickname)`, `timeout(person, minutes)`, `clear_timeout(person)`. These are explicit actions, not automatic moderation. The equivalent methods are available on a fetched Member without the person argument.
- Nickname reset: pass `None` or an empty string. Timeout duration is in **minutes**, from 0 (clear) to 40320 (28 days); `Member.timeout_until` reflects the returned Unix expiry timestamp in seconds. Refetch the member after mutations to obtain a fresh snapshot. Member lookup requires the Server members setting in the developer portal; server permissions and role hierarchy still apply.
- Message operations: `channel.history(before=...)` (one page; alternatively `after` or `around`), `channel.pins()`, `channel.trigger_typing()`, `message.pin()`, `unpin()`, `add_reaction(emoji)`, `remove_reaction(emoji)`, `delete()`.

### Moderation request contracts

The following contracts were verified with a dedicated Bot token on 2026-12-30 JST:

| Operation | REST method and path | JSON body |
| --- | --- | --- |
| Nickname | `PATCH /api/v1/servers/{server}/members/{person}` | `{"nick":"New name"}` (empty string resets) |
| Timeout | `PATCH /api/v1/servers/{server}/members/{person}` | `{"quiet":1}` (minutes; 0 clears) |
| Kick | `DELETE /api/v1/servers/{server}/members/{person}` | none |
| Ban | `PUT /api/v1/servers/{server}/bans/{person}` | `{}` (required; omission previously returned HTTP 415) |
| Unban | `DELETE /api/v1/servers/{server}/bans/{person}` | none |

```python
member = await server.fetch_member(person_id)
await member.change_nickname("Support")
await member.change_nickname(None)
await member.timeout(1)
await member.clear_timeout()
# member.ban(), member.unban(), member.kick() are explicit actions.
member = await server.fetch_member(person_id)
print(member.nick, member.timeout_until)
```

Low-level SDK helpers are `client.change_nickname(server, person, nickname)`,
`client.timeout_member(server, person, minutes)`, `client.clear_member_timeout(server, person)`,
`client.kick_member(server, person)` and `client.set_member_ban(server, person, banned=True/False)`.
Unbanning a member does not rejoin the server; re-invite the bot afterwards.
The test verified the new nickname, the returned timeout timestamp, the cleared fields, and ban list membership.
See [manual tests](../tests/README.md) for repeatable probes.

All requests use the existing Bot authorization transport; 403/404 errors are returned to the caller. The server remains the authority for access and feature availability.

### Named permissions and detailed role edits

```python
P = matador.Permissions
role = await server.create_role(
    "Support", permissions=P.from_flags(view_channels=True, send_messages=True)
)
await role.edit(hoist=True, mentionable=False)

category = await server.create_category(
    "Support",
    overwrites=[matador.PermissionOverwrite.from_flags(role, view_channels=True)],
)
await category.set_permissions(role, view_channels=True, send_messages=False)
await category.set_permissions("789", member=True, view_channels=True)
await category.delete_overwrite("789")
```

- `Permissions` contains the 26 named bits from the community SDK; bit 12 is unknown. Flags can be combined with `|`, constructed from lowercase keyword names using `from_flags`, and modified with `with_flags` (which retains unknown bits). `contains` checks literal bits, not effective access.
- `set_permissions` replaces the entire overwrite for one target. `True` allows, `False` denies, and `None` or omission is neutral. A raw member ID requires `member=True`; a User/Member model is detected automatically. Use `delete_overwrite` to remove the rule. Category propagation to child channels is server-controlled and not assumed by the SDK.
- `role.edit(name=..., permissions=..., hoist=..., mentionable=...)` patches only supplied fields. Permissions replace the full mask, including zero. `role.permissions` is a mask or `None` if absent; use `role.permissions.with_flags(...)` only when you have a current mask. The model updates locally after a successful edit, not a fresh fetch.
- `server.reorder_roles([...])` submits the entire ordered list of role IDs once. The SDK does not infer which end has higher rank; verify the correct order on a test server before using it.
- Role colour and icon editing are not implemented: their Bot API fields and upload contract are unverified. The web UI supports them but may use different endpoints.
- Selfbots are not supported. The Bot client requires a Bot token. `OAuthClient` supports authorized user profile and server lookup as documented; it does not provide user-session message automation. Do not extract or share browser session credentials.

## Commands

### Prefix commands

```python
@bot.command("add", aliases=["sum"])
async def add(ctx, a: int, b: int):
    await ctx.reply(str(a + b))

@bot.command()
async def say(ctx, *, text: str):
    await ctx.send(text)
```

Supports quoted words (`!say "two words"`), optional defaults, variadic positional arguments, one trailing keyword-only remainder, and conversions to str/int/float/bool/User/Role/Channel. Unknown prefix commands are ignored.
Use `@commands.check(predicate)` with a sync/async predicate receiving the context. `on_command_error(ctx, error)` can override default handling.
Bot-originated messages are skipped when the author flag or bot's own ID is available.

### Slash and context-menu commands

```python
@bot.slash_command(about="Pick a colour", options=[
    commands.Option("colour", "A colour", choices=["pink", "blue"], required=True),
])
async def colour(interaction, colour: str):
    await interaction.reply(colour)

@bot.application_command("Inspect", kind="message", about="Inspect a message")
async def inspect_message(interaction):
    # Context-menu target payload shape is not fully documented.
    await interaction.respond("Selected", private=True)
```

For slash commands options can be inferred from annotations. Types: str → text, int/float → number, bool → flag, User → person, Channel → channel, Role → role. An optional or defaulted option can be declared manually. User/role/channel arguments can be minimal model references if only an ID is supplied.
Explicit options can be a list of `Option` or JSON-compatible dictionaries. `needs` is passed through as the native Matador value; no permission masks are assumed.
`await bot.sync_commands()` replaces the entire remote command list; `server_id=` scopes replacement to a server. On startup, `MATADOR_APP_ID` is recommended because the bot profile schema is not fully documented.

### Interactions

Matador requires an initial answer within five seconds. Initial replies do not carry a bot Authorization header. For slow work:

```python
await interaction.defer(private=True)
# ... finish work ...
await interaction.edit_response("Done")
```

Send the final answer within fifteen minutes. Edits replace the whole response, so resend all fields to preserve them. `interaction.respond(update=True, ...)` updates a component's original message; subsequent edits keep the update flag.
Use `interaction.delete_response()` to remove a response. `interaction.responded` protects against double responses in the same SDK object. Avoid replying again inside a generic event listener if a command callback handles that interaction.

```python
@bot.menu("place")
async def place(interaction):
    await interaction.respond(", ".join(interaction.values), private=True)

@bot.button("report")
async def report(interaction):
    await interaction.show_form(matador.Form("report-form", "Report").add_field(
        id="text", label="Details", long=True
    ))

@bot.form("report-form")
async def report_form(interaction):
    text = interaction.options.get("text", "")
    await interaction.respond("Report received", private=True)
```

`@bot.autocomplete("command-or-suggestion-name")` handles a `suggest` interaction by its documented event `name`; use `await interaction.suggest(choices)` with the native choices array. The exact suggestion payload/name format is not described in the public docs, so test it against the live service.

## Webhooks

A posting webhook has a secret URL, separate from bot authentication:

```python
hook = matador.Webhook(os.environ["MATADOR_WEBHOOK_URL"])
await hook.send("Build passed", name="CI", previews=False)
```

For a signed incoming application event, use the raw bytes before JSON parsing:

```python
if not matador.verify_signature(key, request.headers.get("matador-signature", ""), raw_body):
    # Return an HTTP 401 or 403.
    ...
```

The verifier checks a five-minute window, uses HMAC SHA-256 and constant-time comparison. Persist processed event IDs to prevent replay/duplicate handling; verification does not itself deduplicate or run an HTTP server. For command delivery via signed endpoints, the official docs say to return the interaction answer directly; return the native JSON body yourself.

## OAuth2

`OAuthClient` supplies the documented discovery, authorization URL, code exchange, profile, authorized-server and refresh requests. `pkce_pair()` creates a random verifier and S256 challenge. Save a random state and verifier in a secure session, validate state on callback, and store rotated refresh tokens securely. This SDK does not validate OpenID Connect ID token signatures/issuer/audience/nonce. Use an established OIDC library for authentication.

## HTTP and limitations

`await client.request("GET", "/api/v1/bot")` is the low-level escape hatch.
It encodes JSON, maps API failures to `HTTPException` subclasses, and retries explicit 429 rejections using Retry-After or one second. It never automatically replays ambiguous failed writes after timeouts or 5xx. Server-side rate limits are documented as 1,000 bot requests per 20 seconds and 10 messages per channel per eight seconds; webhooks are limited to 30 posts per minute. No distributed/proactive rate limiter is included.

The official page does not enumerate the full REST surface, gateway event set, full response schema, permission flags, or file upload encoding. The experimental helpers above are not official API guarantees. Voice streaming and undocumented gateway opcodes remain unsupported. Use the raw APIs for newly documented features. Some model field variants, suggestion events, OAuth response details, additional upload types and undocumented features remain to be verified. The successful live probes do not guarantee every API variant or future server behavior.
