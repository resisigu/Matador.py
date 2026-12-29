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
MATADOR_DEBUG=1 python tests/live_bot.local.py
```

The SDK logs every application WebSocket frame's type/length, event name, parsed-message metadata and prefix dispatch result, without printing message text, authorization headers or interaction tokens. On Windows PowerShell, set `$env:MATADOR_DEBUG="1"` before launching. The current tracked script enables debug by default.

If the local copy predates the fix, run `git pull` and `python -m pip install -e .` first; do not overwrite your gitignored file containing credentials. Verify the imported version with `python -c "import matador; print(matador.__version__, matador.__file__)"`. To run a fresh prefix-only probe, leave both IDs unset and execute `python tests/live_bot.py` (enter the token at the hidden prompt).

- No `gateway event=MESSAGE_CREATE` after a human sends a message: check the app's Message content setting, reconnect after changing it, ensure the bot has access to the channel, and verify that slash interactions still arrive on this same process. The SDK cannot create a gateway event which the service did not send.
- `content_present=False`: body is not delivered; the SDK does not fetch a redacted body.
- `prefix failed`: inspect the safe error type/status.
- `prefix completed: ping`: the handler finished successfully.

Try these messages in the private test server:

- `!ping` (reply)
- `!add 2 3` (integer arguments)
- `!echo hello world` (trailing text argument)
- `!card` (card, buttons, menu, and form)
- `/sdk_ping`, `/sdk_poll`, `/sdk_wait` (if both IDs were configured and command registration was confirmed).

Slash command synchronization replaces **all** commands for the application within the specified test server. A confirmation is required; this script never synchronizes global commands. Use a dedicated test application/server.

Stop with Ctrl+C. Do not commit a real token. If you accidentally expose a token, reset it in the portal immediately.

The manual bot is not executed by CI and is not distributed on PyPI.

### 0.2.0 live probes

Pull the latest code, then run `python tests/live_bot.py` and enter the Bot token at the hidden prompt. Set both `MATADOR_APP_ID` and `MATADOR_TEST_SERVER` to enable slash command registration and server-scoped probes. This avoids overwriting your existing local token file.

- `!sdkhelp`: command list.
- `!sdkinfo`: cached server and category counts.
- `!sdkmessage`: sends a test message and attempts fetch, edit, reaction, pin, unpin, history and deletion. Individual failures are reported.
- `!sdkresources`: creates a uniquely named category, text channel and zero-permission role, then tests rename, role edit, category overwrite and member fetch. Resources are retained even if a step fails; inspect and delete them manually.

Run these only in a dedicated private test server. The bot requires the corresponding server and channel permissions. The resource probe does not validate voice channels, role ordering, member role assignment, kick/ban, file uploads, OAuth, webhooks, reconnection, or effective inherited permissions. Those require separate targeted tests or fixtures; passing these probes does not establish that all SDK functions work.
