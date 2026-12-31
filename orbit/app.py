"""Start the engine, lab, brain and memory together, and stop them cleanly."""

import asyncio
import json
import logging
import secrets
import signal
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

import httpx
import uvicorn

from orbit.api import create_app
from orbit.board import Board
from orbit.brain.brain import Brain
from orbit.brain.companies import COMPANIES, choose
from orbit.bridge.connect import gateway, listed
from orbit.bridge.forwarder import SEARCH
from orbit.config import Limits, load_limits
from orbit.engine import Engine
from orbit.helpers.breaker import Breaker
from orbit.helpers.builder import Builder
from orbit.helpers.coordinator import Swarm
from orbit.helpers.judge import Judge
from orbit.helpers.learner import Learner
from orbit.helpers.scout import Scout
from orbit.identity import owner_id
from orbit.lab.connect import fly_lab
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.memory.off import Off
from orbit.memory.pinecone import Pinecone
from orbit.memory.record import Backend, MemoryDown
from orbit.models import Role
from orbit.paths import data_dir, move_data
from orbit.search import Tavily

PORT = 8377
KEYS = ".orbit-keys.json"

log = logging.getLogger("orbit")


class StartError(Exception):
    pass


def owner_key(folder: Path) -> str:
    """Made once and kept in the data folder."""
    path = folder / KEYS
    if path.is_file():
        return str(json.loads(path.read_text())["owner"])
    key = secrets.token_urlsafe(32)
    path.write_text(json.dumps({"owner": key}))
    path.chmod(0o600)
    return key


async def _backend(
    found: dict[str, str], http: httpx.AsyncClient, local: bool, say: Callable[[str], None]
) -> Backend:
    if local:
        say("memory: LOCAL word match, for tests. It is forgotten when Orbit stops.")
        return LocalMemory()
    try:
        if "pinecone" not in found:
            raise MemoryDown("no Pinecone connector")
        pinecone = Pinecone(found["pinecone"], http)
        await pinecone.ensure_index()
    except MemoryDown as error:
        say(f"memory: off, {error}")
        return Off(str(error))
    say(f"memory: {pinecone.kind}")
    return pinecone


@asynccontextmanager
async def running(
    folder: Path, local_memory: bool, say: Callable[[str], None]
) -> AsyncGenerator[tuple[Engine, Brain, Memory]]:
    """Everything Orbit needs: the folder's orbit.toml, and the data folder's .env and database."""
    limits_file = folder / "orbit.toml"
    limits = load_limits(limits_file) if limits_file.is_file() else Limits()
    data = data_dir()
    if moved := move_data(folder, data):
        say(f"moved {', '.join(moved)} to {data}")
    database = data / "orbit.db"
    owner = owner_id(database)
    env = data / ".env"
    async with httpx.AsyncClient() as http, gateway(env, http, limits.brain_connector) as base:
        found = await listed(http, base)
        try:
            company, address = choose(found, base, limits.brain_company, limits.brain_connector)
        except ValueError as error:
            raise StartError(str(error)) from None
        say(f"brain: {company}")
        brain = Brain(COMPANIES[company][1](address, http), limits)
        how = f"through the {SEARCH} connector" if SEARCH in found else "keyless"
        say(f"search: Tavily, {how}")
        memory = Memory(await _backend(found, http, local_memory, say), owner)
        lab = fly_lab(env, limits, owner)
        say("lab: checking the golden Sprite and forking spares")
        await lab.start()
        try:
            board = Board(brain, memory)
            engine = Engine(
                database,
                Swarm(brain, memory, keep=data / "jobs"),
                {
                    Role.SCOUT: Scout(Tavily(http, connector=found.get(SEARCH, ""))),
                    Role.BUILDER: Builder(brain, board),
                    Role.BREAKER: Breaker(brain, board),
                    Role.JUDGE: Judge(brain, board),
                },
                limits,
                lab,
                brain,
                Learner(brain, memory),
            )
            try:
                yield engine, brain, memory
            finally:
                await engine.close()
        finally:
            await lab.close()


async def serve(folder: Path, port: int, local_memory: bool, say: Callable[[str], None]) -> None:
    async with running(folder, local_memory, say) as (engine, brain, memory):
        app = create_app(engine, owner_key(data_dir()), brain=brain, memory=memory)
        config = uvicorn.Config(
            app, host="127.0.0.1", port=port, log_level="warning", timeout_graceful_shutdown=2
        )
        server = uvicorn.Server(config)
        # uvicorn would raise the signal again afterwards and cut the clean-up short.
        server.capture_signals = nullcontext  # type: ignore[method-assign]
        stop_on_signals(lambda: setattr(server, "should_exit", True))
        say(f"Orbit is listening on http://127.0.0.1:{port}. Press Ctrl+C to stop.")
        await server.serve()
        say("stopping: deleting copies")


def stop_on_signals(stop: Callable[[], None]) -> None:
    loop = asyncio.get_running_loop()

    def handler(number: int, frame: object) -> None:
        loop.call_soon_threadsafe(stop)

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if number := getattr(signal, name, None):
            signal.signal(number, handler)
