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
from orbit.box import Box
from orbit.brain.brain import Brain
from orbit.brain.companies import COMPANIES, choose
from orbit.bridge.connect import gateway, listed
from orbit.bridge.forwarder import SEARCH
from orbit.config import Limits, load_limits
from orbit.engine import Engine
from orbit.gate import carry_out, open_pull_request
from orbit.github import GitHub
from orbit.helpers.breaker import Breaker
from orbit.helpers.builder import Builder
from orbit.helpers.coordinator import Swarm
from orbit.helpers.files import Files, pending
from orbit.helpers.judge import Judge
from orbit.helpers.learner import Learner
from orbit.helpers.repos import Repos, proposed
from orbit.helpers.scout import Scout
from orbit.identity import owner_id
from orbit.lab.connect import fly_lab
from orbit.lab.golden import golden_name
from orbit.lab.grants import GrantCloud
from orbit.lab.lab import Lab
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.memory.off import Off
from orbit.memory.pinecone import Pinecone
from orbit.memory.record import Backend, MemoryDown
from orbit.memory.scoped import ScopedMemory
from orbit.models import JobView, Role
from orbit.paths import data_dir, move_data
from orbit.search import Tavily
from orbit.site import SiteOptions, add_site, keep_awake_while_working
from orbit.voice import Voice

PORT = 8377
# The port the Sprite's public address leads to.
HOSTED_PORT = 8080
# The live site's copies have names of their own: "live" is never part of a laptop's owner id,
# so neither side's clean-up can see the other's.
LIVE_PREFIX = "lab2-orbit-live-"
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


def live_prefix(owner: str) -> str:
    return f"{LIVE_PREFIX}{owner}-"


def hosted_lab(data: Path, limits: Limits, owner: str) -> Lab:
    """Copies made with this Sprite's own grants. No token is read, because none is there."""
    fewer = limits.hosted.model_dump()
    limits = limits.model_copy(update=fewer)
    prefix = live_prefix(owner)
    cloud = GrantCloud(prefix, golden_name(prefix), data / "copies.json")
    return Lab(cloud, limits, prefix)


@asynccontextmanager
async def running(
    folder: Path, local_memory: bool, say: Callable[[str], None], hosted: bool = False
) -> AsyncGenerator[tuple[Engine, Brain, Memory, Voice | None]]:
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
        box = Box(found["box"], http) if "box" in found else None
        say(f"files: {'Box, through its connector' if box else 'no Box connector'}")
        voice = Voice(found["deepgram"], http) if "deepgram" in found else None
        say(f"voice: {'Deepgram, through its connector' if voice else 'no Deepgram connector'}")
        github = GitHub(found["github"], http) if "github" in found else None
        say(f"GitHub: {'through its connector' if github else 'no GitHub connector'}")
        memory = Memory(await _backend(found, http, local_memory, say), owner)
        lab = hosted_lab(data, limits, owner) if hosted else fly_lab(env, limits, owner)
        scoped = ScopedMemory(memory)
        say("lab: checking the golden Sprite and forking spares")
        await lab.start()
        try:
            board = Board(brain, scoped)
            engine = Engine(
                database,
                # On a server nobody can open a folder, and its path is nobody's business.
                Swarm(
                    brain,
                    scoped,
                    keep=None if hosted else data / "jobs",
                    box=box is not None,
                    github=github is not None,
                ),
                {
                    Role.SCOUT: Scout(
                        Tavily(http, connector=found.get(SEARCH, "")),
                        Files(brain, box),
                        Repos(brain, github),
                    ),
                    Role.BUILDER: Builder(brain, board),
                    Role.BREAKER: Breaker(brain, board),
                    Role.JUDGE: Judge(brain, board),
                },
                limits,
                lab,
                brain,
                Learner(brain, scoped),
            )

            async def agreed(job: JobView) -> str | None:
                if (proposal := proposed(job)) and github:
                    return await open_pull_request(proposal, github)
                write = pending(job)
                return await carry_out(write, box) if write and box else None

            engine.on_yes = agreed
            try:
                yield engine, brain, memory, voice
            finally:
                await engine.close()
        finally:
            await lab.close()


async def serve(
    folder: Path, port: int, local_memory: bool, say: Callable[[str], None], hosted: bool = False
) -> None:
    async with running(folder, local_memory, say, hosted) as (engine, brain, memory, voice):
        key = owner_key(data_dir())
        limits_file = folder / "orbit.toml"
        limits = load_limits(limits_file) if limits_file.is_file() else Limits()
        app = create_app(engine, key, brain=brain, memory=memory)
        options = SiteOptions(visitors=hosted, public=hosted)
        add_site(app, engine, key, limits, brain, memory, options, voice)
        host = "0.0.0.0" if hosted else "127.0.0.1"
        config = uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="warning",
            timeout_graceful_shutdown=2,
            server_header=False,
        )
        server = uvicorn.Server(config)
        # uvicorn would raise the signal again afterwards and cut the clean-up short.
        server.capture_signals = nullcontext  # type: ignore[method-assign]
        stop_on_signals(lambda: setattr(server, "should_exit", True))
        say(f"Orbit is listening on http://{host}:{port}. Press Ctrl+C to stop.")
        awake = asyncio.create_task(keep_awake_while_working(engine)) if hosted else None
        try:
            await server.serve()
        finally:
            if awake:
                awake.cancel()
        say("stopping: deleting copies")


def stop_on_signals(stop: Callable[[], None]) -> None:
    loop = asyncio.get_running_loop()

    def handler(number: int, frame: object) -> None:
        loop.call_soon_threadsafe(stop)

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if number := getattr(signal, name, None):
            signal.signal(number, handler)
