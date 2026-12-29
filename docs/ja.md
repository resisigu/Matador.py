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
python -m pip install --pre Matador.py
export MATADOR_TOKEN="トークン"
export MATADOR_APP_ID="アプリID"
python bot.py
```

PyPIからインストールできます。`--pre` はアルファ版を対象にする指定です。トークンはGitHubに公開しないでください。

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

詳細は [APIガイド](guide.md) と [サンプル](../examples/) を参照してください。

**注意:** 現在はアルファ版です。公式ドキュメントを基に実装・モックテストしていますが、Gateway認証とプレフィックス・スラッシュコマンドは実Botで確認されていますが、他の機能の実環境互換性は未確認のものがあります。公開されていない機能やDiscord独自の権限・Intent仕様は含めていません。
