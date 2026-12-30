"""The orbit command: serve, ask and connectors."""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import httpx

from orbit.app import PORT, owner_key, serve
from orbit.brain.gemini import Gemini
from orbit.brain.provider import ProviderError
from orbit.brain.settings import FLASH, LITE
from orbit.bridge.connect import gateway, listed
from orbit.client import ask
from orbit.memory.pinecone import Pinecone
from orbit.memory.record import MemoryDown


def say(text: str) -> None:
    print(text, flush=True)


async def typed() -> str | None:
    """The owner's answer from the terminal, if there is one to type it."""
    if not sys.stdin.isatty():
        return None
    return (await asyncio.to_thread(input, "your answer> ")).strip() or None


async def connectors(folder: Path) -> bool:
    """Show which connectors answer. True if both of ours work."""
    async with httpx.AsyncClient() as http, gateway(folder / ".env", http) as base:
        found = await listed(http, base)
        fine = True
        for name in ("gemini", "pinecone"):
            if name not in found:
                say(f"{name:<9} not connected to this Sprite")
                fine = False
                continue
            try:
                if name == "gemini":
                    offered = await Gemini(found[name], http).models()
                    missing = [model for model in (FLASH, LITE) if model not in offered]
                    note = f"missing {', '.join(missing)}" if missing else f"{FLASH}, {LITE}"
                    fine = fine and not missing
                else:
                    pinecone = Pinecone(found[name], http)
                    await pinecone.ensure_index()
                    note = f"index {pinecone.index}, Documents API"
                say(f"{name:<9} working: {note}")
            except (ProviderError, MemoryDown) as error:
                say(f"{name:<9} connected but not working: {error}")
                fine = False
        return fine


def main() -> None:
    parser = argparse.ArgumentParser(prog="orbit")
    parser.add_argument("--port", type=int, default=PORT)
    commands = parser.add_subparsers(dest="command", required=True)
    serving = commands.add_parser("serve", help="start Orbit")
    serving.add_argument("--local-memory", action="store_true", help="for tests: no Pinecone")
    asking = commands.add_parser("ask", help="send a job to a running Orbit and watch it")
    asking.add_argument("request")
    commands.add_parser("connectors", help="show which connectors work")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    folder = Path.cwd()
    try:
        if args.command == "serve":
            asyncio.run(serve(folder, args.port, args.local_memory, say))
        elif args.command == "ask":
            url = f"http://127.0.0.1:{args.port}"
            asyncio.run(ask(url, owner_key(folder), args.request, say, typed))
        elif not asyncio.run(connectors(folder)):
            raise SystemExit(1)
    except httpx.ConnectError:
        raise SystemExit("could not connect. Is `orbit serve` running?") from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
