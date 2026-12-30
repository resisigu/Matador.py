# Matador.py tests

## Automated tests

These use a local mock server and require **no real Bot token**.

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

## Full bot example / 通常のBot実装例

[`live_bot.py`](live_bot.py) is a working example for building a real bot, not an API test runner. It contains standard prefix and slash commands, cards/buttons/menus/forms, event and error handling, member moderation, and channel/role creation and assignment. It does not create test resources or run administrative actions on startup.

Install the SDK, invite your Bot, and enable **Message content** in the developer portal for prefix commands. Enable **Server members** if using member lookup.

```bash
python -m pip install -e .
export MATADOR_TOKEN="YOUR_BOT_TOKEN"
python tests/live_bot.py
```

Public commands work with just a token. Set the following optional environment variables before starting to enable more of the example. The SDK does not load .env files automatically.

| Variable | Purpose |
| --- | --- |
| `MATADOR_PREFIX` | Command prefix (default `!`). |
| `MATADOR_APP_ID` | Application ID, if needed for command synchronization. |
| `MATADOR_COMMAND_SERVER` | Server ID for registering slash commands. |
| `MATADOR_SYNC_COMMANDS=1` | Explicitly replace application commands in the configured scope. Off by default; use only when updating command definitions. |
| `MATADOR_SYNC_GLOBAL=1` | Explicitly allow global synchronization when no command server is specified. |
| `MATADOR_ADMIN_SERVER` | Server ID where management commands are authorized. |
| `MATADOR_ADMIN_IDS` | Comma-separated trusted human operator user IDs. |
| `MATADOR_ASSIGNABLE_ROLE_IDS` | Comma-separated IDs of reviewed, non-privileged roles that the operators may assign/remove. |

Try `!ping`, `!help`, `!serverinfo`, and (after slash command registration) `/ping`, `/help`, `/about`, `/tools`. The utilities menu demonstrates buttons, native menus and a text-length form.

For example, to enable management commands for an operator in one server:

```bash
export MATADOR_ADMIN_SERVER="123456789"
export MATADOR_ADMIN_IDS="987654321"
export MATADOR_ASSIGNABLE_ROLE_IDS="123456790"
python tests/live_bot.py
```

The IDs shown are placeholders; use your actual server, operator and reviewed role IDs. Administrators can run:

| Command | Purpose |
| --- | --- |
| `!memberinfo <user>` | Fetch member, nickname and timeout info. |
| `!kick <user>`, `!ban <user>`, `!unban <user>` | Remove, ban and unban a member. |
| `!timeout <user> <minutes>`, `!untimeout <user>` | Set or clear a timeout. |
| `!nick <user> <name>`, `!resetnick <user>` | Change or reset a nickname. |
| `!category <name>` | Create a category. |
| `!textchannel <name> [category ID]`, `!voicechannel <name> [category ID]` | Create a channel; quote names containing spaces. |
| `!role <name>` | Create a zero-permission role. |
| `!addrole <user> <role>`, `!removerole <user> <role>` | Assign or remove a configured role. |

Use numeric IDs or member/role mentions for user and role arguments. Management commands are real operations, not simulations, and default to disabled. The allowlist is application-level authorization, not automatic server-role permission detection. The Bot must also have the appropriate platform permissions/role hierarchy. Review permissions, operational logging, hosting and command behavior before using this starting point in a production community.

## Manual live test / 実際のBotでのテスト

For API verification only, use [`live_audit.py`](live_audit.py). This preserves the separate `!sdk*` probes.

1. In the Matador developer portal, obtain your Bot token, invite your bot to a **private test server**, and enable **Message content** for prefix commands.
2. Copy the editable test bot and install the SDK:

```bash
python -m pip install -e .
cp tests/live_audit.py tests/live_audit.local.py
```

On Windows PowerShell use `Copy-Item tests/live_audit.py tests/live_audit.local.py` instead of `cp`.

3. Open `tests/live_audit.local.py` and set the values at the top:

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
MATADOR_DEBUG=1 python tests/live_audit.local.py
```

The SDK logs every application WebSocket frame's type/length, event name, parsed-message metadata and prefix dispatch result, without printing message text, authorization headers or interaction tokens. On Windows PowerShell, set `$env:MATADOR_DEBUG="1"` before launching. The current tracked script enables debug by default.

If the local copy predates the fix, run `git pull` and `python -m pip install -e .` first; do not overwrite your gitignored file containing credentials. Verify the imported version with `python -c "import matador; print(matador.__version__, matador.__file__)"`. To run a fresh prefix-only probe, leave both IDs unset and execute `python tests/live_audit.py` (enter the token at the hidden prompt).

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

Pull the latest code, then run `python tests/live_audit.py` and enter the Bot token at the hidden prompt. Set both `MATADOR_APP_ID` and `MATADOR_TEST_SERVER` to enable slash command registration and server-scoped probes. This avoids overwriting your existing local token file.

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


### 0.3.1 verified permission events

`test_permissions.py` covers server-role permission resolution and
owner/admin/moderator distinctions, wrong server/channel and identity,
missing evidence, role revocation, membership races, disconnects, typed
events and the prefix/slash check decorators.

A dedicated live Bot-authenticated test verified the real member response,
owner and bot Administrator status, temporary role mask 0 → 1 → 0,
role membership add/remove, channel creation, overwrite updates and cleanup.
The real peer target was a test Bot; human non-owner command authorization
is covered by fixtures. No credentials or live server IDs are included.
