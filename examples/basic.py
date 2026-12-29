from matador.ext import commands

bot = commands.Bot("!")


@bot.event
async def on_ready():
    print("Ready:", bot.user)


@bot.command()
async def ping(ctx):
    await ctx.reply("Pong!")


@bot.command()
async def add(ctx, a: int, b: int):
    await ctx.reply(str(a + b))


if __name__ == "__main__":
    bot.run()
