# Matador.py 日本語ガイド

Matador.chat向けの非公式Python SDKです。discord.pyに慣れた開発者が使いやすいよう、イベントデコレーターやBotクラスを備えています。

## 実際のBotでテストする

トークン不要の自動テストとは別に、GitHub内の [手動テストBot](https://github.com/resisigu/Matador.py/tree/main/tests) を用意しています。
`tests/live_bot.py` を `tests/live_bot.local.py` にコピーし、先頭の `TOKEN` にトークンを設定して起動できます。
ローカルのコピーはGit管理対象外です。スラッシュコマンドを試す場合はテスト用サーバーIDとアプリIDも設定してください。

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
MATADOR_DEBUG=1 python tests/live_bot.local.py
```

トークンを入れたローカルファイルは上書きしないでください。診断ログはイベント名と受信状況、本文の有無、コマンドの実行結果を表示します（トークンや本文は出力しません）。`MESSAGE_CREATE` が来ない場合は、Botのチャンネルアクセス権限とMessage content設定を確認し、再接続してください。設定が合っていても受信できない場合は、Matador側の配信状況を調べる必要があります。通常は `command_server` を指定しない場合、スラッシュコマンドは全サーバー向けに登録されます。

## 0.2.0の実験機能

カテゴリ作成・子チャンネル作成、チャンネルのトピック・権限設定・削除、履歴取得、ピン、リアクション、入力中表示、メッセージ削除、ロール作成・名前変更・削除・付与・解除、Kick/Ban/Unbanを追加しました。

```python
category = await server.create_category("Support")
channel = await server.create_text_channel("tickets", category=category)
```

これらはコミュニティSDKのAPI実装を参考にしており、公式仕様にない部分は実験版として提供します。モックテスト済みですが、新しいAPIは実Botで未確認です。一般ユーザーのログイントークンは使用せず、権限を付与した検証Botで確認してください。

リポジトリのルートで `python -m pip install -e .` を実行した後、`python tests/probe_resources.py` を実行すると、専用テストサーバーにカテゴリとチャンネルを作成して、トピック・送信・履歴・リアクションを確認できます。作成した検証用リソースは確認のため残します。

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

**注意:** 0.2.0は通常リリースですが、引き続き開発中です。Gateway認証とプレフィックス・スラッシュコマンドは実Botで確認されています。他の機能にはモックテストのみの実験的APIが含まれ、実環境での互換性を保証するものではありません。
