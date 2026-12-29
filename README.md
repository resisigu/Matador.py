# Matador.py

An **unofficial**, asynchronous Python SDK for building bots for [Matador.chat](https://matador.chat/).
Inspired by the developer experience of discord.py, but implemented independently using the
[Matador developer documentation](https://matador.chat/developers/docs).

**Status:** 0.1.0a2 — alpha. Protocol fixtures and local mock-server tests are included.
The gateway and prefix pipeline have been regression-tested against local protocol fixtures. Live bot authentication/event delivery still needs confirmation with a real Matador token.
This project is not affiliated with or endorsed by Matador.chat.

## Installation

Python 3.10 or later. Once the distribution is published to PyPI:

```bash
python -m pip install --pre Matador.py
```

The import name is `matador`. For now, install from a local checkout of this repository:

```bash
git clone https://github.com/resisigu/Matador.py.git
cd Matador.py
python -m pip install -e .
```

## Your first bot

1. Create an app in the [developer portal](https://matador.chat/developers).
2. Open **Bot**, reset/copy its token, and enable **Message content** if you want prefix commands.
3. Invite the bot to a server with the app's invitation link.
4. Set your token and application ID in your environment. Never commit a bot token.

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

If prefix commands do not respond, use `commands.Bot("!", debug=True)` or set `MATADOR_DEBUG=1`. The logs distinguish missing gateway events, omitted content, sender lookup, and command failures. See [live testing](https://github.com/resisigu/Matador.py/tree/main/tests) in the repository.

> Matador's documented command registration is a bulk **replacement** of your application's commands.
> Define the full command set before startup. While developing, use
> `commands.Bot(command_server="SERVER_ID")` to limit registration to your test server.
> Disable startup registration with `auto_sync=False` if you share the application with another process.

## Features

| API | Implementation |
| --- | --- |
| Bot login | `Client.login()`, Bot authorization header |
| Gateway | Async WebSocket, READY, reconnect/backoff, raw events, sharding parameters |
| Events | `@bot.event`, `@bot.listen()`, `wait_for()` |
| Text commands | `@bot.command()`, aliases, typed arguments, checks |
| Application commands | `@bot.slash_command()`, text/number/flag/person/channel/role options, context commands |
| Messages | Send, reply, read, edit, cards, buttons, menus, previews |
| Interactions | Respond, private response, defer, edit/delete response, button/menu/form/suggest handlers |
| Server APIs | Create channels with permission overwrites, retrieve members |
| Incoming endpoints | HMAC-SHA256 webhook signature verifier |
| Posting webhooks | Standalone send, edit and delete |
| OAuth2 | PKCE, authorization URL, token exchange/refresh, discovery, profile and authorized servers |
| HTTP | JSON, errors, 429 retries; raw request escape hatch |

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
python -m twine check dist/*
```

The local tests simulate the documented protocol. No live account or token is required.
See the API guide for coverage and intentionally unsupported or experimental features.

## License

MIT — see [LICENSE](LICENSE). The repository's existing license is preserved.
