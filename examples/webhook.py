import asyncio
import os

import matador


async def main():
    webhook = matador.Webhook(os.environ["MATADOR_WEBHOOK_URL"])
    await webhook.send("Build completed", name="CI")


if __name__ == "__main__":
    asyncio.run(main())
