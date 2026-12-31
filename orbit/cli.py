"""The orbit command: serve, ask and connectors."""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import httpx

from orbit.app import HOSTED_PORT, PORT, owner_key, serve
from orbit.brain.companies import COMPANIES, choose
from orbit.brain.provider import ProviderError
from orbit.bridge.connect import gateway, listed
from orbit.client import ask
from orbit.config import Limits, load_limits
from orbit.memory.pinecone import Pinecone
from orbit.memory.record import MemoryDown
from orbit.paths import data_dir, move_data


def say(text: str) -> None:
    print(text, flush=True)


async def typed() -> str | None:
    """The owner's answer from the terminal, if there is one to type it."""
    if not sys.stdin.isatty():
        return None
    return (await asyncio.to_thread(input, "your answer> ")).strip() or None


async def settings(url: str, key: str, args: argparse.Namespace) -> None:
    """Show the team, after changing whatever was named."""
    headers = {"Authorization": f"Bearer {key}"}
    async with httpx.AsyncClient(base_url=url, headers=headers, timeout=60) as http:
        if args.role:
            given = {k: getattr(args, k) for k in ("count", "model", "effort", "tries")}
            change = {k: v for k, v in given.items() if v is not None}
            response = await http.put(f"/settings/{args.role}", json=change)
            if response.is_error:
                raise SystemExit(response.json()["detail"])
        options = (await http.get("/options")).json()
        if args.always_all is not None:
            options["always_all"] = args.always_all == "on"
        if args.daily_usd is not None:
            options["daily_usd"] = args.daily_usd
        (await http.put("/options", json=options)).raise_for_status()
        for who, role in (await http.get("/settings")).json().items():
            say(
                f"{who:<8} {role['count']} x {role['model']}, "
                f"effort {role['effort']}, {role['tries']} tries"
            )
        say(f"always use all: {'on' if options['always_all'] else 'off'}")
        say(f"daily limit: ${options['daily_usd']:g}")


async def connectors(data: Path, limits: Limits) -> bool:
    """Show which connectors answer. True if a model company and Pinecone both work."""
    async with (
        httpx.AsyncClient() as http,
        gateway(data / ".env", http, limits.brain_connector) as base,
    ):
        found = await listed(http, base)
        fine = True
        try:
            name, address = choose(found, base, limits.brain_company, limits.brain_connector)
            catalog, adapter = COMPANIES[name]
            offered = await adapter(address, http).models()
            wanted = [model.name for model in catalog.models]
            if missing := [model for model in wanted if model not in offered]:
                say(f"{name:<10} connected, but missing {', '.join(missing)}")
                fine = False
            else:
                say(f"{name:<10} working: {', '.join(wanted)}")
        except (ValueError, ProviderError) as error:
            say(f"brain      not working: {error}")
            fine = False
        try:
            if "pinecone" not in found:
                raise MemoryDown("not connected to this Sprite")
            pinecone = Pinecone(found["pinecone"], http)
            await pinecone.ensure_index()
            say(f"pinecone   working: index {pinecone.index}, Documents API")
        except MemoryDown as error:
            say(f"pinecone   not working: {error}")
            fine = False
        return fine


def _limits(folder: Path) -> Limits:
    file = folder / "orbit.toml"
    return load_limits(file) if file.is_file() else Limits()


def main() -> None:
    parser = argparse.ArgumentParser(prog="orbit")
    parser.add_argument("--port", type=int, default=PORT)
    commands = parser.add_subparsers(dest="command", required=True)
    serving = commands.add_parser("serve", help="start Orbit")
    serving.add_argument("--local-memory", action="store_true", help="for tests: no Pinecone")
    serving.add_argument(
        "--hosted", action="store_true", help="on its own Sprite, open to visitors"
    )
    asking = commands.add_parser("ask", help="send a job to a running Orbit and watch it")
    asking.add_argument("request")
    commands.add_parser("connectors", help="show which connectors work")
    team = commands.add_parser("settings", help="show or change the team on a running Orbit")
    team.add_argument("role", nargs="?", choices=["orbit", "scout", "builder", "breaker"])
    team.add_argument("--count", type=int, help="the most of this kind a job may use, 1 to 6")
    team.add_argument("--model")
    team.add_argument("--effort", help="one of the model's own levels")
    team.add_argument("--tries", type=int)
    team.add_argument("--always-all", choices=["on", "off"])
    team.add_argument("--daily-usd", type=float)
    args = parser.parse_args()
    folder = Path.cwd()
    data = data_dir()
    move_data(folder, data)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.command == "serve":
        (data / "logs").mkdir(exist_ok=True)
        handlers.append(logging.FileHandler(data / "logs" / "orbit.log", encoding="utf-8"))
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(name)s: %(message)s", handlers=handlers
    )
    try:
        if args.command == "serve":
            port = HOSTED_PORT if args.hosted else args.port
            asyncio.run(serve(folder, port, args.local_memory, say, args.hosted))
        elif args.command == "ask":
            url = f"http://127.0.0.1:{args.port}"
            asyncio.run(ask(url, owner_key(data), args.request, say, typed))
        elif args.command == "settings":
            url = f"http://127.0.0.1:{args.port}"
            asyncio.run(settings(url, owner_key(data), args))
        elif not asyncio.run(connectors(data, _limits(folder))):
            raise SystemExit(1)
    except httpx.ConnectError:
        raise SystemExit("could not connect. Is `orbit serve` running?") from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
