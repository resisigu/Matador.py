# Matador.py tests

## Automated tests

These use a local mock server and require **no real Bot token**.

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

## Manual live test / 実際のBotでのテスト

1. In the Matador developer portal, obtain your Bot token, invite your bot to a **private test server**, and enable **Message content** for prefix commands.
2. Copy the editable test bot and install the SDK:

```bash
python -m pip install -e .
cp tests/live_bot.py tests/live_bot.local.py
```

On Windows PowerShell use `Copy-Item tests/live_bot.py tests/live_bot.local.py` instead of `cp`.

3. Open `tests/live_bot.local.py` and set the values at the top:

```python
TOKEN = "YOUR_BOT_TOKEN"
APP_ID = ""           # Application ID; optional for prefix testing
TEST_SERVER_ID = ""   # Private test server ID; optional for prefix testing
PREFIX = "!"
```

The local copy is ignored by Git. Alternatively, run the original script without editing it: it reads `MATADOR_TOKEN` or prompts for the token without echoing it. `MATADOR_APP_ID` and `MATADOR_TEST_SERVER` can also be set as environment variables.

4. Launch the bot:

```bash
python tests/live_bot.local.py
```

The terminal also prints `[RAW MESSAGE EVENT]` when the gateway emits an event with `MESSAGE` in its name, even if its type differs from `MESSAGE_CREATE`. When a message is parsed, it prints a `[MESSAGE]` line with its channel, author, bot flag, and content. This is diagnostic output; it does not print tokens or raw interaction payloads.\n\nIf `content=''` or the `[MESSAGE]` line never appears, the gateway delivery/schema needs investigation. If the line shows `!ping` but no reply appears, check the following `[ERROR]` output for the command/reply failure.\n\nTry these messages in the private test server:
- `!ping` (reply)
- `!add 2 3` (integer arguments)
- `!echo hello world` (trailing text argument)
- `!card` (card, buttons, menu, and form)
- `/sdk_ping`, `/sdk_poll`, `/sdk_wait` (if both IDs were configured and command registration was confirmed).

Slash command synchronization replaces **all** commands for the application within the specified test server. A confirmation is required; this script never synchronizes global commands. Use a dedicated test application/server.

Stop with Ctrl+C. Do not commit a real token. If you accidentally expose a token, reset it in the portal immediately.

The manual bot is not executed by CI and is not distributed on PyPI.
