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
TEST_SERVER_ID = ""   # Private test server ID; optional for basic prefix testing
TEST_OPERATOR_ID = "" # Human operator user ID; required for moderation probes
TEST_TARGET_BOT_ID = "" # Separate disposable test bot user ID (not application ID)
PREFIX = "!"
```

The local copy is ignored by Git. Alternatively, run the original script without editing it: it reads `MATADOR_TOKEN` or prompts for the token without echoing it. `MATADOR_APP_ID`, `MATADOR_TEST_SERVER`, `MATADOR_TEST_OPERATOR` and `MATADOR_TEST_TARGET_BOT` can also be set as environment variables. Enable **Server members** in the developer portal for member lookup.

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
- `/sdk_ping`, `/sdk_poll`, `/sdk_wait`, `/sdk_lifecycle` (creates, edits and deletes its own private response) (if both IDs were configured and command registration was confirmed).

Slash command synchronization replaces **all** commands for the application within the specified test server. A confirmation is required; this script never synchronizes global commands. Use a dedicated test application/server.

Stop with Ctrl+C. Do not commit a real token. If you accidentally expose a token, reset it in the portal immediately.

The manual bot is not executed by CI and is not distributed on PyPI.

### 0.3.0 live probes

Pull the latest code, then run `python tests/live_bot.py` and enter the Bot token at the hidden prompt. Set both `MATADOR_APP_ID` and `MATADOR_TEST_SERVER` to enable slash command registration and server-scoped probes. This avoids overwriting your existing local token file.

- `!sdkhelp`: command list.
- `!sdkinfo`: bot identity, member lookup, cached server/category counts and visible role masks.
- `!sdkmessage`: tests typing, history, pins, message send/fetch/edit, reactions, pin/unpin, deletion, file upload and attachment. If a successful send returns no message ID, it looks up only the uniquely named message authored by the test bot. Individual failures are reported.
- `!sdkresources`: creates uniquely named text, nested text, category, voice and zero-permission role resources. Tests rename/topic, role edit/assignment, overwrites and member fetch. Resources are retained even if a step fails.
- `!sdkdelete`: removes only resources created by this running process.

### Moderation probes (opt-in)

1. Invite a **separate disposable test bot** to the private test server. Configure its **user ID**, the private test server ID and your own human operator user ID as shown above. No second bot token is needed.
2. Give the testing bot the corresponding moderation permissions and a higher role than the target bot. Enable Server members in its portal.
3. Run these commands as the configured operator in the configured private test server:

| Command | What it tests |
| --- | --- |
| `!sdkmoderation` | Change and verify nickname; restore original nickname; apply and verify one-minute timeout; clear it. Skips timeout if the target already has one. |
| `!sdkban confirm` | Ban the target; verify member lookup returns 404 and the ban list contains the target; attempt immediate unban in a finally block and verify removal. Re-invite the target afterwards. |
| `!sdkunban confirm` | Recovery command if the paired ban/unban test was interrupted; only removes the configured target's ban. |
| `!sdkkick confirm` | Kick the target and verify member lookup returns 404. Re-invite it afterwards. |

Nickname/timeout/Ban cleanup is attempted even when an API request or verification fails. Inspect the individual results; interruption or a failed cleanup may require manual recovery. The moderation commands refuse other servers, operators, human targets and the testing bot itself (the unban recovery command checks the configured target's ban). No moderation happens on startup.

Run all probes only in a dedicated private test server. Role ordering, other channel kinds, OAuth, webhooks, reconnects and effective inherited permissions need separate targeted tests or fixtures. Passing these probes does not establish that all SDK functions work.
