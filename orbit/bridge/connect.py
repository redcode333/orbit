"""Reach the connectors: directly on a Sprite, otherwise through orbit-dev and the port proxy."""

import asyncio
import hashlib
import os
import shutil
import socket
import subprocess
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import httpx

from orbit.bridge.forwarder import name
from orbit.lab.connect import read_setting
from orbit.lab.fly import FlyClient, FlyError

GATEWAY = "http://sprite.internal/v1/gateway"
# Not starting with the lab's prefix, and allowed by connectors that admit "orbit".
DEV = "orbit-dev"
PORT = 8765
FOLDER = "/home/sprite/orbit"
TOKEN = "ORBIT_DEV_TOKEN"


class BridgeError(Exception):
    pass


async def listed(http: httpx.AsyncClient, base: str) -> dict[str, str]:
    """Each connector, by the name it is known by, and the address its calls go to."""
    response = await http.get(f"{base}/list", timeout=30)
    response.raise_for_status()
    return {name(c): f"{base}/{c['provider']}/{c['id']}" for c in response.json()["connections"]}


async def on_a_sprite(http: httpx.AsyncClient) -> bool:
    try:
        return (await http.get(f"{GATEWAY}/list", timeout=3)).is_success
    except httpx.HTTPError:
        return False


@asynccontextmanager
async def gateway(env_file: Path, http: httpx.AsyncClient, extra: str = "") -> AsyncGenerator[str]:
    """The base address of the connector gateway, for as long as the block runs."""
    if await on_a_sprite(http):
        yield GATEWAY
        return
    token = read_setting(env_file, TOKEN)
    await _set_up(token, extra)
    async with _proxy(token) as base:
        await _ready(http, base)
        yield base


async def _set_up(token: str, extra: str) -> None:
    """Put today's forwarder in orbit-dev and keep it running there."""
    code = (Path(__file__).parent / "forwarder.py").read_bytes().replace(b"\r\n", b"\n")
    cloud = FlyClient(token, DEV)
    try:
        # A public address would let anyone use the connectors.
        url = (await cloud.info(DEV)).get("url_settings", {})
        if url.get("auth") != "sprite":
            raise BridgeError(f"{DEV} has a public address. Make it private before going on.")
        await cloud.write(DEV, f"{FOLDER}/forwarder.py", code)
        process = {
            # Fly refuses an empty argument.
            "argv": [
                "/usr/bin/python3",
                f"{FOLDER}/forwarder.py",
                str(PORT),
                *filter(None, [extra]),
            ],
            # A changed program changes the definition, which restarts the service.
            "env": {"FORWARDER": hashlib.sha256(code).hexdigest()[:12]},
        }
        await cloud.service(DEV, "forwarder", {"process": process, "restart": "always"})
    except FlyError as error:
        if error.status == 404:
            raise BridgeError(f"there is no Sprite named {DEV}. See the README.") from None
        raise
    finally:
        await cloud.close()


@asynccontextmanager
async def _proxy(token: str) -> AsyncGenerator[str]:
    fly = shutil.which("fly") or shutil.which("fly", path=str(Path.home() / ".fly" / "bin"))
    if fly is None:
        raise BridgeError(
            "flyctl is needed for the port proxy: https://fly.io/docs/flyctl/install/"
        )
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    # The token goes in the environment, where other users cannot list it.
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("FLY_", "SPRITE"))} | {
        "SPRITE_TOKEN": token,
        "FLY_NO_PROMPT": "1",
    }
    process = await asyncio.create_subprocess_exec(
        fly,
        "sprites",
        "proxy",
        "-s",
        DEV,
        f"{port}:{PORT}",
        env=environment,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        # A group of its own, so that Ctrl+C does not end it while Orbit is still cleaning up.
        start_new_session=True,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


async def _ready(http: httpx.AsyncClient, base: str) -> None:
    for _ in range(30):
        try:
            await listed(http, base)
            return
        except (httpx.HTTPError, ValueError, KeyError):
            await asyncio.sleep(1)
    raise BridgeError(f"the port proxy to {DEV} did not answer")
