import os
import matador
from matador.ext import commands

bot = commands.Bot(command_server=os.getenv("MATADOR_TEST_SERVER"))


@bot.slash_command(about="Create a poll")
async def poll(interaction: matador.Interaction, question: str):
    await interaction.respond(
        card=matador.Card(title=question, color="#fc2673"),
        buttons=[matador.Button("Yes", id="yes", main=True),
                 matador.Button("No", id="no", color="red"),
                 matador.Button("Explain", id="explain")],
    )


@bot.button("yes")
async def yes(interaction):
    await interaction.respond("You voted yes!", private=True)


@bot.button("no")
async def no(interaction):
    await interaction.respond("You voted no!", private=True)


@bot.button("explain")
async def explain(interaction):
    form = matador.Form("reason", "Why?").add_field(id="text", label="Your reason", long=True)
    await interaction.show_form(form)


@bot.form("reason")
async def reason(interaction):
    await interaction.respond("Thank you!", private=True)


if __name__ == "__main__":
    bot.run()
