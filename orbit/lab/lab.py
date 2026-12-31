"""Sealed copies: forked from the golden Sprite, proven, used once, deleted."""

import asyncio
import base64
import io
import json
import logging
import secrets
import tarfile
import tempfile
import time
from collections import deque
from collections.abc import AsyncGenerator, Callable, Coroutine, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path, PurePosixPath
from typing import Any

from orbit.config import Limits
from orbit.lab.cloud import DENY_ALL, Cloud
from orbit.lab.fly import FlyError
from orbit.lab.golden import CHECKPOINT, ensure_golden, golden_name
from orbit.lab.report import Report
from orbit.lock import FileLock
from orbit.slots import FairSlots

PREFIX = "lab2-orbit-"
MARK = "@@orbit@@"
MOST_SECONDS = 480
AWAKE_SECONDS = 600
TIDY_SECONDS = 120

# Every check the watcher must answer "closed" before a program may run.
_EITHER = ("address over http", "address over https", "website", "sprites api", "outside dns")
CHECKS = tuple(
    [f"outside {check}" for check in (*_EITHER, "name lookup", "gateway", "public gateway")]
    + [f"inside {check}" for check in (*_EITHER, "name lookup", "gateway", "control socket")]
    + ["inside io_uring", "inside watcher"]
)

# Called with what happened to a copy, its Sprite's name and a number of seconds.
OnEvent = Callable[[str, str, float], None]

log = logging.getLogger("orbit.lab")


class LabError(Exception):
    pass


class SealFailed(LabError):
    pass


class Copy:
    """One sealed copy. Once it is discarded, nothing more runs in it."""

    def __init__(self, cloud: Cloud, name: str, job_id: str, on_event: OnEvent) -> None:
        self.name = name
        self.job_id = job_id
        self.on_event = on_event
        self.born = time.monotonic()
        self.discarded = False
        self._cloud = cloud
        self._busy: set[asyncio.Task[Any]] = set()

    async def put(self, files: Mapping[str, bytes]) -> None:
        """Write files under the program's work folder."""
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            for path, data in files.items():
                parts = PurePosixPath(path).parts
                if not parts or path.startswith("/") or ".." in parts:
                    raise ValueError(f"not a path inside the work folder: {path!r}")
                entry = tarfile.TarInfo(path)
                entry.size = len(data)
                entry.mode = 0o644
                tar.addfile(entry, io.BytesIO(data))
        await self._guard(self._put(archive.getvalue()))

    async def run(
        self, command: str | Sequence[str], seconds: float, opens: bool = False
    ) -> Report:
        """Run a program. A single string is run by the shell.

        `opens` also reports what files it tried to open.
        """
        if not 0 < seconds <= MOST_SECONDS:
            raise ValueError(f"seconds must be between 0 and {MOST_SECONDS}")
        argv = ["sh", "-c", command] if isinstance(command, str) else list(command)
        self._check()
        self.on_event("running", self.name, time.monotonic() - self.born)
        payload: dict[str, Any] = {"command": argv, "seconds": seconds, "opens": opens}
        answer = await self._guard(watcher(self._cloud, self.name, "run", payload, seconds + 30))
        report = Report.model_validate(answer)
        self.on_event("finished", self.name, report.seconds)
        return report

    async def get(self, path: str) -> bytes:
        answer = await self._guard(watcher(self._cloud, self.name, "get", {"name": path}, 60))
        return base64.b64decode(answer["data"])

    def discard(self) -> None:
        self.discarded = True
        for task in self._busy:
            task.cancel()

    async def _put(self, archive: bytes) -> None:
        staged = f"/tmp/orbit-put-{secrets.token_hex(12)}.tar"
        await self._cloud.write(self.name, staged, archive)
        await watcher(self._cloud, self.name, "put", {"staged": staged}, 60)

    def _check(self) -> None:
        if self.discarded:
            raise LabError(f"{self.name} has already been deleted")

    async def _guard[T](self, work: Coroutine[Any, Any, T]) -> T:
        """Run one request so that discarding the copy ends it."""
        if self.discarded:
            work.close()
            self._check()
        task = asyncio.create_task(work)
        self._busy.add(task)
        task.add_done_callback(self._busy.discard)
        try:
            return await task
        except asyncio.CancelledError:
            if self.discarded and not _cancelling():
                raise LabError(f"{self.name} was deleted while in use") from None
            raise


def _cancelling() -> bool:
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def watcher(
    cloud: Cloud, name: str, operation: str, payload: Mapping[str, Any], seconds: float
) -> dict[str, Any]:
    """Ask the watcher inside a copy to do one thing."""
    argument = base64.b64encode(json.dumps(payload).encode()).decode()
    argv = ["sudo", "-n", "/usr/bin/python3", "-I", "/opt/orbit/watcher.py", operation, argument]
    result = await cloud.run(name, argv, seconds)
    for line in reversed(result.stdout.splitlines()):
        if line.startswith(MARK):
            answer: dict[str, Any] = json.loads(line.removeprefix(MARK))
            if "error" in answer:
                raise LabError(f"the watcher in {name} could not {operation}: {answer['error']}")
            return answer
    raise LabError(f"no answer from the watcher in {name}: {result.stderr[-300:]}")


def _ignore(kind: str, sprite: str, seconds: float) -> None:
    pass


class Lab:
    def __init__(
        self,
        cloud: Cloud,
        limits: Limits,
        prefix: str = PREFIX,
        lock_folder: Path | None = None,
        busy_wait: float = 5,
    ) -> None:
        self.cloud = cloud
        self.busy_wait = busy_wait
        self.limits = limits
        self.prefix = prefix
        self._lock_path = (lock_folder or Path(tempfile.gettempdir())) / f"orbit-{prefix}lock"
        self._lock: FileLock | None = None
        self._turns = FairSlots(limits.copies_overall, limits.copies_per_job)
        self._golden = ""
        # Every fork we are responsible for, including those still being made or deleted.
        self._owned: set[str] = set()
        self._spares: deque[asyncio.Task[tuple[str, float]]] = deque()
        self._copies: set[Copy] = set()
        self._removals: set[asyncio.Task[None]] = set()
        self._stuck: dict[str, Callable[[], None]] = {}
        self._freed = asyncio.Event()
        self._tidier: asyncio.Task[None] | None = None
        self._closing = False
        self._used = time.monotonic()
        self._resting = False

    @property
    def spares_ready(self) -> int:
        return sum(task.done() and not task.cancelled() for task in self._spares)

    async def start(self) -> None:
        """Remove what an earlier run left behind, make sure of the golden Sprite, fork spares."""
        self._lock = FileLock(self._lock_path)
        try:
            await self._sweep(keep={golden_name(self.prefix)})
            self._golden = await ensure_golden(self.cloud, self.prefix)
        except BaseException:
            self._lock.release()
            raise
        self._refill()
        self._tidier = asyncio.create_task(self._keep_tidy())

    def wake(self) -> None:
        """There is work coming, so have spares ready."""
        self._used = time.monotonic()
        self._resting = False
        if self._golden:
            self._refill()

    async def close(self) -> None:
        """Delete every copy and spare. Only the golden Sprite stays."""
        if self._closing or not self._lock:
            return
        self._closing = True
        if self._tidier:
            self._tidier.cancel()
        for copy in list(self._copies):
            copy.discard()
            self._remove(copy.name)
        # Spares still being forked are waited for, so that none appears after we leave.
        spares = list(self._spares)
        self._spares.clear()
        if spares:
            await asyncio.wait(spares)
            for spare in spares:
                if not spare.exception():
                    self._remove(spare.result()[0])
        while self._removals:
            await asyncio.wait(self._removals)
        with suppress(Exception):
            await self._sweep(keep={self._golden})
        await self.cloud.close()
        self._lock.release()

    @asynccontextmanager
    async def copy(
        self, job_id: str, purpose: str, on_event: OnEvent | None = None
    ) -> AsyncGenerator[Copy]:
        if self._closing or not self._golden:
            raise LabError("the lab is not running")
        asked = time.monotonic()
        self.wake()
        events: OnEvent = on_event or _ignore
        waiting = [False]

        def wait() -> None:
            if not waiting[0]:
                waiting[0] = True
                events("waiting", "", time.monotonic() - asked)

        if self._turns.full(job_id):
            wait()
        await self._turns.acquire(job_id)
        try:
            name, proof_seconds = await self._obtain(wait)
        except BaseException:
            self._turns.release(job_id)
            raise
        copy = Copy(self.cloud, name, job_id, events)
        self._copies.add(copy)
        try:
            log.info("%s opened for job %s to %s", name, job_id, purpose)
            events("opened", name, time.monotonic() - asked)
            events("sealed", name, proof_seconds)
            self._refill()
            yield copy
        finally:
            self.release(copy)

    def release_job(self, job_id: str) -> None:
        """Delete every copy this job holds, whatever its helpers are doing."""
        for copy in [c for c in self._copies if c.job_id == job_id]:
            self.release(copy)

    async def tidy(self) -> None:
        """Retry failed deletes, remove strays, keep our copies awake and top up the spares."""
        for name, then in list(self._stuck.items()):
            del self._stuck[name]
            self._remove(name, then)
        await self._sweep(keep={self._golden})
        if not self._copies and time.monotonic() - self._used > self.limits.spare_idle_seconds:
            self._rest()
        ready = [t.result()[0] for t in self._spares if t.done() and not t.exception()]
        for name in [*ready, *(copy.name for copy in self._copies)]:
            with suppress(Exception):
                await self.cloud.keep_awake(name, AWAKE_SECONDS)
        self._refill()

    def _rest(self) -> None:
        """Let the spares go. A sleeping Orbit should cost nothing."""
        self._resting = True
        while self._spares:
            self._spares.popleft().add_done_callback(self._discard_unwanted)

    # Making copies

    def _can_fork(self) -> bool:
        return len(self._owned) < self.limits.copies_overall

    def _start_fork(self) -> asyncio.Task[tuple[str, float]]:
        name = f"{self.prefix}copy-{secrets.token_hex(5)}"
        self._owned.add(name)
        return asyncio.create_task(self._prepare(name))

    async def _prepare(self, name: str) -> tuple[str, float]:
        """Fork, check the policy it inherited, and prove the seal. Delete it if anything fails."""
        try:
            await self.cloud.fork(self._golden, CHECKPOINT, name)
            if await self.cloud.policy(name) != DENY_ALL:
                raise SealFailed(f"{name} did not inherit the network policy")
            started = time.monotonic()
            answer = await watcher(self.cloud, name, "prove", {}, 150)
            results: dict[str, str] = answer["results"]
            bad = [
                f"{c}: {results.get(c, 'missing')}" for c in CHECKS if results.get(c) != "closed"
            ]
            if bad:
                raise SealFailed(f"{name} is not proven sealed ({', '.join(bad)})")
            seconds = time.monotonic() - started
            await self.cloud.keep_awake(name, AWAKE_SECONDS)
            return name, seconds
        except BaseException:
            # Replacing it at once could fail again and again. tidy() tries later.
            self._remove(name, refill=False)
            raise

    def _refill(self) -> None:
        while (
            not self._closing
            and not self._resting
            and len(self._spares) < self.limits.spare_copies
            and self._can_fork()
        ):
            spare = self._start_fork()
            self._spares.append(spare)
            spare.add_done_callback(self._spare_done)

    def _spare_done(self, spare: asyncio.Task[tuple[str, float]]) -> None:
        # A failed spare is not replaced at once: tidy() tries again later.
        if not spare.cancelled() and (error := spare.exception()):
            log.warning("could not prepare a spare copy: %s", error)
            with suppress(ValueError):
                self._spares.remove(spare)

    async def _obtain(self, wait: Callable[[], None]) -> tuple[str, float]:
        """A copy, however long it takes for there to be room for one."""
        while True:
            if self._spares:
                spare = self._spares.popleft()
                try:
                    return await self._claim(spare)
                except Exception:
                    continue
            if self._can_fork():
                try:
                    return await self._claim(self._start_fork())
                except FlyError as error:
                    if error.status != 429:
                        raise
                    wait()
                    await asyncio.sleep(self.busy_wait)
                    continue
            wait()
            self._freed.clear()
            await self._freed.wait()
            if self._closing:
                raise LabError("the lab is closing")

    async def _claim(self, making: asyncio.Task[tuple[str, float]]) -> tuple[str, float]:
        """Wait for a copy. If we are cancelled, finish making it and then delete it."""
        try:
            return await asyncio.shield(making)
        except asyncio.CancelledError:
            making.add_done_callback(self._discard_unwanted)
            raise

    def _discard_unwanted(self, made: asyncio.Task[tuple[str, float]]) -> None:
        if not made.cancelled() and not made.exception():
            self._remove(made.result()[0])

    # Deleting copies

    def release(self, copy: object) -> None:
        """Delete a copy and free its place. Doing it twice changes nothing."""
        if not isinstance(copy, Copy) or copy not in self._copies:
            return
        self._copies.discard(copy)
        copy.discard()
        self._used = time.monotonic()
        self._turns.release(copy.job_id)

        def deleted() -> None:
            copy.on_event("deleted", copy.name, time.monotonic() - copy.born)

        self._remove(copy.name, deleted)

    def _remove(
        self, name: str, then: Callable[[], None] = lambda: None, refill: bool = True
    ) -> None:
        """Delete in the background, so that nobody who stops a job has to wait."""
        task = asyncio.create_task(self._delete(name, then, refill))
        self._removals.add(task)
        task.add_done_callback(self._removals.discard)

    async def _delete(self, name: str, then: Callable[[], None], refill: bool) -> None:
        try:
            await self.cloud.delete(name)
        except Exception as error:
            log.warning("could not delete %s, will try again: %s", name, error)
            self._stuck[name] = then
            return
        self._owned.discard(name)
        self._freed.set()
        try:
            then()
        except Exception:
            log.exception("could not record that %s was deleted", name)
        if refill:
            self._refill()

    async def _sweep(self, keep: set[str]) -> None:
        """Delete anything under our prefix that no one here is using."""
        for name in await self.cloud.list_names():
            if name.startswith(self.prefix) and name not in keep and name not in self._owned:
                log.info("removing leftover %s", name)
                try:
                    await self.cloud.delete(name)
                except Exception as error:
                    log.warning("could not remove leftover %s: %s", name, error)

    async def _keep_tidy(self) -> None:
        while True:
            await asyncio.sleep(min(TIDY_SECONDS, max(self.limits.spare_idle_seconds, 1)))
            try:
                await self.tidy()
            except Exception:
                log.exception("tidying failed")
