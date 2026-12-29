# Matador.py 日本語ガイド

Matador.chat向けの非公式Python SDKです。discord.pyに慣れた開発者が使いやすいよう、イベントデコレーターやBotクラスを備えています。

## 実際のBotでテストする

トークン不要の自動テストとは別に、GitHub内の [手動テストBot](https://github.com/resisigu/Matador.py/tree/main/tests) を用意しています。
`tests/live_bot.py` を `tests/live_bot.local.py` にコピーし、先頭の `TOKEN` にトークンを設定して起動できます。
ローカルのコピーはGit管理対象外です。スラッシュコマンドを試す場合はテスト用サーバーIDとアプリIDも設定してください。

## 起動

1. MatadorのDeveloper Portalでアプリを作成。
2. Bot画面からトークンを取得し、アプリIDを控える。
3. 招待リンクからテスト用サーバーに追加。
4. テキストコマンドを使う場合は、BotのMessage contentを有効にする。

```bash
python -m pip install -e .
export MATADOR_TOKEN="トークン"
export MATADOR_APP_ID="アプリID"
python examples/basic.py
```

PyPI公開後は `python -m pip install --pre Matador.py` でインストールできる予定です。トークンはGitHubに公開しないでください。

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

詳細は [APIガイド](guide.md) と [サンプル](../examples/) を参照してください。

**注意:** 初版はアルファ版です。公式ドキュメントを基に実装・モックテストしていますが、実際のBotトークンを使った結合テストは未実施です。公開されていない機能やDiscord独自の権限・Intent仕様は含めていません。
