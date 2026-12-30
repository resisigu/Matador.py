# Matador.py 日本語ガイド

Matador.chat向けの非公式Python SDKです。discord.pyに慣れた開発者が使いやすいよう、イベントデコレーターやBotクラスを備えています。

## 普段使いのBot実装例

[`tests/live_bot.py`](../tests/live_bot.py) はテスト専用ではなく、通常のBot開発の見本です。イベント、プレフィックス・スラッシュコマンド、カード・ボタン・メニュー・フォーム、Kick/Ban/Timeout、カテゴリ・チャンネル・ロール管理、エラー処理を実装しています。

```bash
python -m pip install -e .
export MATADOR_TOKEN="Botトークン"
python tests/live_bot.py
```

管理コマンドは初期状態で無効です。`MATADOR_ADMIN_SERVER` と `MATADOR_ADMIN_IDS` に対象サーバー・実行を許可するユーザーID（カンマ区切り）を設定します。付与・解除できるロールは `MATADOR_ASSIGNABLE_ROLE_IDS` に設定します。Bot側の権限とロール順位も必要です。

スラッシュコマンドを初回登録・更新する場合は `MATADOR_COMMAND_SERVER` と `MATADOR_SYNC_COMMANDS=1` を設定してください。指定範囲のアプリコマンドを一括置換します。全体登録は別途 `MATADOR_SYNC_GLOBAL=1` を明示しない限り実行しません。

詳細なコマンド一覧・設定方法は [Bot実装例の説明](../tests/README.md) を参照してください。APIの実機検証専用スクリプトは [`tests/live_audit.py`](../tests/live_audit.py) に分離しています。

## 起動

1. MatadorのDeveloper Portalでアプリを作成。
2. Bot画面からトークンを取得し、アプリIDを控える。
3. 招待リンクからサーバーに追加し、利用するチャンネルの閲覧・送信権限を付与。
4. テキストコマンドを使う場合は、BotのMessage contentを有効にする。

```bash
python -m pip install Matador.py
export MATADOR_TOKEN="トークン"
export MATADOR_APP_ID="アプリID"
python bot.py
```

0.2.0以降は通常リリースとしてPyPIからインストールできます。`--pre` は不要です。既存のインストールを更新する場合は `python -m pip install -U Matador.py` を使用してください。トークンはGitHubに公開しないでください。

```python
from matador.ext import commands

bot = commands.Bot("!")

@bot.event
async def on_ready():
    print("起動完了！")

@bot.command()
async def ping(ctx):
    await ctx.reply("Pong!")

@bot.slash_command(about="挨拶します")
async def hello(interaction, name: str):
    await interaction.respond(f"こんにちは、{name}さん！", private=True)

bot.run()
```

- `!ping` は通常のメッセージで反応します。
- `/hello` はMatadorのコマンドです。起動時の登録は既存の全コマンドを置き換えます。
- テスト時は `commands.Bot("!", command_server="テストサーバーID")` をおすすめします。
- 5秒以内に応答できない場合は `await interaction.defer()`、完了後に `await interaction.edit_response("完了")` を利用します。

## プレフィックスが反応しない場合

```bash
git pull
python -m pip install -e .
MATADOR_DEBUG=1 python tests/live_bot.py
```

トークンを入れたローカルファイルは上書きしないでください。診断ログはイベント名と受信状況、本文の有無、コマンドの実行結果を表示します（トークンや本文は出力しません）。`MESSAGE_CREATE` が来ない場合は、Botのチャンネルアクセス権限とMessage content設定を確認し、再接続してください。設定が合っていても受信できない場合は、Matador側の配信状況を調べる必要があります。通常は `command_server` を指定しない場合、スラッシュコマンドは全サーバー向けに登録されます。

## 0.3.0の機能・実機検証

カテゴリ作成・子チャンネル作成、チャンネルのトピック・権限設定・削除、履歴取得、ピン、リアクション、入力中表示、メッセージ削除、ロール作成・詳細編集・削除・付与・解除、Kick/Ban/Unban、ニックネーム変更・タイムアウト設定と解除に対応しています。

```python
category = await server.create_category("Support")
channel = await server.create_text_channel("tickets", category=category)
```

これらはコミュニティSDKのAPI実装を参考にしており、公式仕様にない部分は実験版として提供します。モックテストに加え、2026-12-30に専用のテストサーバーでカテゴリ・チャンネル・ロール操作、メッセージ、ファイル送信、Kick/Ban/Unban、ニックネーム変更・復元、タイムアウト設定・解除をBot認証で確認しました。一般ユーザーのログイントークンは使用せず、権限を付与した検証Botで確認してください。

リポジトリのルートで `python -m pip install -e .` を実行した後、`python tests/probe_resources.py` を実行すると、専用テストサーバーにカテゴリとチャンネルを作成して、トピック・送信・履歴・リアクションを確認できます。作成した検証用リソースは確認のため残します。

### メンバー管理（0.3.0）

```python
member = await server.fetch_member(user_id)

await member.change_nickname("新しいニックネーム")
await member.change_nickname(None)   # 元のユーザー名に戻す
await member.timeout(10)             # 10分間
await member.clear_timeout()

# 明示的に実行する管理操作
# await member.kick()
# await member.ban()
# await member.unban()
```

- `Server` からも `change_nickname(user_id, nickname)`、`timeout(user_id, minutes)`、`clear_timeout(user_id)`、`kick(user_id)`、`ban(user_id)`、`unban(user_id)` を呼べます。
- タイムアウトは分単位（0〜40320）。0で解除、`member.timeout_until` はUnix秒、`member.nick` はニックネームです。変更後の値は再取得してください。
- メンバー取得にはDeveloper Portalの **Server members** を有効にし、管理操作には適切な権限・ロール順位が必要です。
- BanのHTTP 415はJSON本文 `{}` を送ることで修正しました。Unban後も再招待が必要です。
- 手動検証用の `tests/live_audit.py` では別のテストBotと実行者IDを設定し、`!sdkmoderation`、`!sdkban confirm`、`!sdkunban confirm`、`!sdkkick confirm` を実行できます。詳しくは [テスト手順](../tests/README.md)。

### カテゴリ・ロールの権限設定

```python
P = matador.Permissions
role = await server.create_role("Support", permissions=P.VIEW_CHANNELS | P.SEND_MESSAGES)
await role.edit(hoist=True, mentionable=False)

category = await server.create_category("Staff")
await category.set_permissions(role, view_channels=True, send_messages=False)
await category.set_permissions("ユーザーIDを数字に置き換える", member=True, view_channels=True)
```

- `True` は許可、`False` は拒否、`None` または省略は未設定。対象の権限上書き全体を置き換えます。
- `category.delete_overwrite(role)` で上書きを解除できます。子チャンネルへの継承・同期はサーバー側の動作に従い、SDKでは保証しません。
- `role.edit(name=..., permissions=..., hoist=..., mentionable=...)` は指定した項目のみ変更します。permissionsは全ビット置換です。
- `server.reorder_roles([...])` はロールIDの完全な並び順を送信します。順位の方向は実環境で要確認です。ロールカラー・アイコンはBot API未確認のため未対応です。
- ユーザーアカウントを自動操作するSelfBOTは未対応です。公式OAuth2の認可されたプロフィール・サーバー情報取得は `OAuthClient` で利用できます。ブラウザのセッショントークンを抽出・使用しないでください。

詳細は [APIガイド](guide.md) と [サンプル](../examples/) を参照してください。

**注意:** 0.3.1は通常リリース向けのバージョンですが、引き続き開発中です。未公開仕様のAPIは実験的機能であり、すべてのオプションや将来の互換性を保証するものではありません。PyPIの公開状況はパッケージページで確認してください。


## 0.4.0: サーバー権限判定・リアルタイムイベント

開発者ポータルの **Server members** をONにしてください。サーバーの所有者と
Administrator権限付きロールを実際のBot API・Gatewayから判定します。IDの手動登録は不要です。

```python
@bot.command()
@commands.has_permissions(administrator=True)
async def config(ctx: commands.Context):
    await ctx.reply("管理者です")

@bot.slash_command(name="settings", about="Admin settings")
@commands.is_administrator()
async def settings(interaction: matador.Interaction):
    await interaction.reply("管理者です", private=True)
```

- `commands.has_permissions(ban_members=True)`: 指定されたサーバー権限をすべて確認。
- `commands.is_server_owner()`: 所有者限定。
- `commands.has_bot_permissions(manage_roles=True)`: Bot自身の権限を独立して確認。
- `await server.fetch_member_permissions(user_id)`: 所有者、Administrator、ロールID、権限マスク、最高ロール順位を取得。
- `await member.fetch_permissions()` / `await ctx.fetch_permissions()` / `await interaction.fetch_permissions()` も利用可能。
- `snapshot.has(matador.Permissions.BAN_MEMBERS)`: 管理者の既知権限バイパスも考慮。
- `snapshot.outranks(other)`: 同一サーバー内のロール順位比較（実際の操作権限とは別）。

実機でロール作成・変更・削除は `SERVER_UPDATE`、メンバーのロール付与・解除は
`MEMBER_UPDATE`、チャンネル作成・削除は `CHANNEL_CREATE` / `CHANNEL_DELETE` と確認しました。
SDKはハンドラ実行前にキャッシュを更新します。
`on_server_updated(before, after)`、`on_member_updated(member)`、
`on_channel_created(channel)`、`on_channel_deleted(channel)` は型付きイベントです。
既存のrawイベントは従来通りです。

権限判定は現在のGatewayロール一覧と毎回のメンバーREST取得を組み合わせます。
API失敗、切断、不明ロール、不完全情報、競合時は許可しません。
権限判定結果はその時点のスナップショットであり、長時間保持せず操作直前に再確認してください。
チャンネル・カテゴリ上書き権限の継承やタイムアウトによる制限、
実際の操作の可否はMatador側で判定されます。


## 0.4.0 開発版（未公開）

Bot認証で確認した招待、Webhook、監査ログ、BAN一覧、アプリ一覧、フィルター、
スレッド、DM、アプリコマンド個別管理、検索、メッセージ編集履歴などを追加しました。
[API対応一覧・移行ガイド](v040.md)に実機確認済み・実験的APIを区別して掲載しています。

オーナーは信頼済みGatewayのowner_idとサーバーチャンネルの所属、イベントで
確認できる本人情報から判定できます。管理者ロールのメンバーは最新のBot REST
メンバー情報とGatewayロール表で判定します。取得不能・切断・矛盾の場合は権限を推測しません。
`fetch_verified_member()`で対象のMemberと権限スナップショットを同時取得できます。

discord.py風の`Guild`、`ctx.guild`、`Embed`、`bot.tree.command`、
`Interaction.response`、`commands.Cog`、`ext.tasks.loop`などを追加。
APIの完全互換ではなく、Matador独自の仕様は維持します。
