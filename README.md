# Matador.py

An **unofficial**, asynchronous Python SDK for building bots for [Matador.chat](https://matador.chat/).
Inspired by the developer experience of discord.py, but implemented independently using the
[Matador developer documentation](https://matador.chat/developers/docs).

**Status:** 0.4.0 — unreleased development version. PyPI publication requires an explicit manual release. Protocol fixtures and local mock-server tests are available in the GitHub repository. The latest published release may differ; check PyPI.
Gateway authentication, prefix/slash commands, interaction responses, messages, file upload, category/channel operations, role operations and moderation have been exercised with Bot credentials in a dedicated test server. Some API variants still have only mock coverage; live compatibility is not guaranteed.
This project is not affiliated with or endorsed by Matador.chat.

## Installation

Python 3.10 or later. Install from [PyPI](https://pypi.org/project/Matador.py/):

```bash
python -m pip install Matador.py
```

Starting with 0.2.0, no `--pre` flag is required. To upgrade an existing installation, run `python -m pip install -U Matador.py`. The import name is `matador`. To develop from a local checkout:

```bash
git clone https://github.com/resisigu/Matador.py.git
cd Matador.py
python -m pip install -e .
```

## Full bot example

[`tests/live_bot.py`](tests/live_bot.py) is a normal, deployable-style bot example with prefix/slash commands, native components, error handling and explicitly authorized management commands. It reads its token from the environment and does not run API probes. See the [setup guide](tests/README.md#full-bot-example--通常のbot実装例). The dedicated API test runner remains available as [`tests/live_audit.py`](tests/live_audit.py).

## Your first bot

1. Create an app in the [developer portal](https://matador.chat/developers).
2. Open **Bot**, reset/copy its token, and enable **Message content** if you want prefix commands.
3. Invite the bot to a server and give it permission to view and send messages in the channels you want to use.
4. Set your token and application ID in your environment. Never commit a bot token.

Save the following Python example as `bot.py`, then set your credentials and run it:

```bash
export MATADOR_TOKEN="YOUR_BOT_TOKEN"
export MATADOR_APP_ID="YOUR_APPLICATION_ID"
python bot.py
```

```python
import matador
from matador.ext import commands

bot = commands.Bot(command_prefix="!")

@bot.event
async def on_ready():
    print("Ready!", bot.user)

@bot.command()
async def ping(ctx):
    await ctx.reply("Pong!")

@bot.slash_command(about="Say hello")
async def hello(interaction: matador.Interaction, name: str = "world"):
    await interaction.respond(f"Hello, {name}!", private=True)

bot.run()  # Reads MATADOR_TOKEN from the environment
```

For a prefix bot you can also use `bot.run("TOKEN")`, but environment variables are safer.
Use `await bot.start()` from an existing asyncio event loop instead of `run()`.

If prefix commands do not respond, use `commands.Bot("!", debug=True)` or set `MATADOR_DEBUG=1`. The logs distinguish missing gateway events, omitted content, sender lookup, and command failures. See the [full bot example](https://github.com/resisigu/Matador.py/blob/main/tests/live_bot.py) and [live testing guide](https://github.com/resisigu/Matador.py/tree/main/tests) in the repository.

> Matador's documented command registration is a bulk **replacement** of your application's commands.
> Define the full command set before startup. While developing, use
> `commands.Bot(command_server="SERVER_ID")` to limit registration to your test server.
> Without `command_server`, commands are registered globally. Disable startup registration with `auto_sync=False` if you share the application with another process.

If no message event appears, check the bot's channel visibility first. Message content must be enabled in the developer portal for ordinary prefix messages.

## Features

| API | Implementation |
| --- | --- |
| Bot login | `Client.login()`, Bot authorization header |
| Gateway | Async WebSocket, READY, reconnect/backoff, live role/member/channel caches, raw and typed events, sharding parameters |
| Events | `@bot.event`, `@bot.listen()`, `wait_for()` |
| Text commands | `@bot.command()`, aliases, typed arguments, checks |
| Application commands | `@bot.slash_command()`, text/number/flag/person/channel/role options, context commands |
| Messages | Send, reply, read, edit, cards, buttons, menus, previews |
| Interactions | Respond, private response, defer, edit/delete response, button/menu/form/suggest handlers |
| Server APIs | Create channels with permission overwrites and optional `parent_id`, retrieve members |
| Incoming endpoints | HMAC-SHA256 webhook signature verifier |
| Posting webhooks | Standalone send, edit and delete |
| OAuth2 | PKCE, authorization URL, token exchange/refresh, discovery, profile and authorized servers |
| HTTP | JSON, errors, 429 retries; raw request escape hatch |

The 0.3.0 SDK includes experimental category and server-management helpers, based on community SDK contracts (see [API guide](https://github.com/resisigu/Matador.py/blob/main/docs/guide.md)). These helpers have mock-server coverage. Category, role and moderation operations, including kick, ban, unban, nickname changes and timeouts, have also been tested with Bot credentials in a dedicated test server. Undocumented routes remain experimental. Successful message sends or edits may return `None` on an empty response.

| Experimental APIs | Helpers |
| --- | --- |
| Channels and categories | `create_category`, `create_text_channel`, `create_voice_channel`, `ChannelKind`, rename, topic, deletion and named permission overwrites |
| Messages | One-page history, pins, reactions, typing and deletion |
| Roles and moderation | Create, edit permissions/hoist/mentionability, reorder, delete and assign roles; kick, ban, unban, nickname changes and timeouts |

### Server permissions and administrator checks (0.4.0)

```python
import matador
from matador.ext import commands

bot = commands.Bot(command_prefix="!")

@bot.command()
@commands.is_administrator()
async def admin(ctx: commands.Context):
    await ctx.reply("Verified server administrator")

@bot.slash_command(name="configure", about="Administrator-only setup")
@commands.has_permissions(administrator=True)
async def configure(interaction: matador.Interaction):
    await interaction.reply("Administrator confirmed", private=True)
```

The same decorators work on prefix commands, application commands and components.
Use `@commands.has_permissions(ban_members=True)` for a specific server-level
permission, `@commands.is_server_owner()` for owner-only actions, and
`@commands.has_bot_permissions(manage_roles=True)` to check the bot's own
permissions independently.

```python
snapshot = await server.fetch_member_permissions(user_id)
print(snapshot.is_owner, snapshot.is_administrator)
print(snapshot.has(matador.Permissions.BAN_MEMBERS))
print(snapshot.top_role_position)
```

Administrator recognition uses the native Matador Administrator bit, verified membership,
and the current gateway role table (including Everyone). Owner commands can also
use verified event identity and current Gateway ownership/channel scope.
Enable **Server members** in Developer Portal. The SDK denies checks when
permissions cannot be verified. No manual administrator ID list is required.
`MemberPermissions.permissions` is the raw role-mask union; `has()` applies the
owner/administrator override for known server-level flags.

**Live events:** `SERVER_UPDATE` refreshes the role and channel table,
`MEMBER_UPDATE` refreshes the member cache, and
`CHANNEL_CREATE` / `CHANNEL_DELETE` update the channel index. Existing raw-event
handlers remain compatible. Optional typed handlers are `on_server_updated(before, after)`,
`on_member_updated(member)`, `on_channel_created(channel)`, and
`on_channel_deleted(channel)`.

Server permission checks do not resolve channel/category-effective rights,
timeout state, or every API moderation restriction. The platform remains
authoritative. See the [permission guide](https://github.com/resisigu/Matador.py/blob/main/docs/guide.md#server-permissions-and-live-events-031).

### Category and role permissions (experimental)

```python
P = matador.Permissions
role = await server.create_role("Support", permissions=P.VIEW_CHANNELS | P.SEND_MESSAGES)
await role.edit(hoist=True, mentionable=False)
category = await server.create_category("Support")
await category.set_permissions(role, view_channels=True, send_messages=True)
```

Channel/category overwrites replace the rule for the selected role or member; omitted flags are neutral. The server determines actual access and inheritance. Role colours and icons are not yet supported. Normal user-account automation (selfbots) is not supported; OAuth2 is available for documented, consented scopes.

### Member moderation

```python
member = await server.fetch_member(user_id)
await member.change_nickname("New nickname")
await member.change_nickname(None)  # reset
await member.timeout(10)  # minutes
await member.clear_timeout()
# Explicit moderation actions:
# await member.kick()
# await member.ban()
# await member.unban()
```

Kick, ban and unban are also available on both `Server` and `Member`. Fetch the member again to read fresh `nick` and `timeout_until` fields. Member lookup requires the **Server members** developer portal setting; moderation requires suitable server permissions and role hierarchy.

The 0.3.0 update fixes the Ban request by including the required JSON body. See [live_audit.py test commands](https://github.com/resisigu/Matador.py/tree/main/tests#030-live-probes) for safe, opt-in nickname/timeout and kick/ban/unban tests against a separate test bot.

### Cards and buttons

```python
@bot.slash_command(about="Ask a question")
async def poll(interaction, question: str):
    await interaction.reply(
        card=matador.Card(title=question, color="#fc2673"),
        buttons=[
            matador.Button("Yes", id="vote:yes", main=True),
            matador.Button("No", id="vote:no", color="red"),
        ],
    )

@bot.button("vote:yes")
async def yes(interaction):
    await interaction.reply("Thanks for voting!", private=True)
```

### Low-level client

```python
import matador

client = matador.Client()

@client.event
async def on_message(message):
    if message.author and not message.author.bot and message.content == "!hello":
        await message.reply("Hello!")

@client.event
async def on_raw_event(event_type, payload):
    # Do not log raw interactions: they include secret response tokens.
    print(event_type)

client.run()
```

## Documentation

- [API guide](docs/guide.md): events, command schemas, models, and interaction lifecycle.
- [日本語ガイド](docs/ja.md): Botの作り方・主な機能・公開手順。
- [Examples](examples): prefix, slash, form, webhook sender.
- [Release process](docs/releasing.md): build, tests, and PyPI Trusted Publishing.

## Development

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
python -m build
python tests/check_distribution.py dist
python -m twine check dist/*
```

The `tests/` directory is excluded from the PyPI wheel and source distribution. The local tests simulate the documented protocol. No live account or token is required.
See the API guide for coverage and intentionally unsupported or experimental features.

## License

MIT — see [LICENSE](LICENSE). The repository's existing license is preserved.


## 0.4.0 preview: discord.py-style development

The original methods remain supported. The preview adds `Guild`, `client.guilds`,
`get_guild`, `ctx.guild`, `Member.add_roles/remove_roles/edit`, `Embed`,
`Interaction.response`, `bot.tree`, Cogs, extensions and interval tasks.

    import matador
    from matador.ext import commands

    bot = commands.Bot(command_prefix="!")

    @bot.command()
    @commands.has_guild_permissions(administrator=True)
    async def settings(ctx):
        await ctx.send(embed=matador.Embed(title=ctx.guild.name,
                                          description="Administrator verified",
                                          color=0x5865F2))

    @bot.tree.command(description="Check connectivity")
    async def ping(interaction: matador.Interaction):
        await interaction.response.send_message("Pong!", ephemeral=True)

See [0.4 API coverage and migration guide](docs/v040.md) for live-confirmed
routes, experimental APIs and compatibility differences. This is not an
exact drop-in replacement for discord.py: Matador IDs, permissions, cards,
intents, interaction capabilities and Gateway protocol differ.
