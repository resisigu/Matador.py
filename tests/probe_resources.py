"""Opt-in, non-destructive live probe for experimental channel helpers.

Run only with a dedicated test bot in a private test server. Leaves uniquely
named test resources behind for inspection, including on a partial failure.
"""
from __future__ import annotations

import asyncio
import os
from getpass import getpass
from uuid import uuid4

import matador


async def main() -> None:
    server_id = input("Test server ID: ").strip()
    if not server_id:
        raise SystemExit("Test server ID required")
    if input(f"Create a category and channel in server {server_id}? [y/N] ").lower() != "y":
        return
    token = os.environ.get("MATADOR_TOKEN") or getpass("Test BOT token: ")
    suffix = uuid4().hex[:8]
    async with matador.Client() as client:
        await client.login(token)
        try:
            category = await client.create_category(server_id, "sdk-test-" + suffix)
            print("Category created:", category.id)
            channel = await client.create_channel(server_id, "api-probe",
                                                  parent_id=category.id)
            print("Channel created:", channel.id)
            print("Check the channel's actual parent in the Matador UI.")
            await channel.set_topic("Experimental SDK probe")
            print("Topic updated")
            sent = await channel.send("Matador.py API probe")
            print("Message sent")
            page = await channel.history()
            print("History received:", len(page))
            if sent is not None:
                await sent.add_reaction("👍")
                print("Reaction added")
        except matador.HTTPException as exc:
            print("API request failed; HTTP", exc.status)
            raise SystemExit(1) from None
    print("Finished. Test resources were retained for inspection.")


if __name__ == "__main__":
    asyncio.run(main())
