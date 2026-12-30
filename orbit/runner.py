"""Runs one helper on one task, inside its limits."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from orbit.config import Limits
from orbit.interfaces import Helper, Lab, SealedCopy
from orbit.models import Done, Failed, Finding, NewFinding, Outcome, Question, Task
from orbit.slots import FairSlots
from orbit.store import Store

# Helpers that ignored every cancel. They are kept referenced and can no longer write.
_abandoned: set[asyncio.Task[Outcome]] = set()


def clean(text: str) -> str:
    """Make any error text safe to save."""
    return text.encode("utf-8", "replace").decode()[:500]


class NoCopies(Exception):
    pass


class HelperRun:
    """The tools one helper is given. Once closed, it can write nothing."""

    def __init__(self, store: Store, task: Task, limit: int, lab: Lab | None) -> None:
        self.cancelled = asyncio.Event()
        # Set when the engine gives up on this run, with the reason.
        self.gave_up = asyncio.Event()
        self.why = ""
        self.helper = task.helper
        self._store = store
        self._task = task
        self._task_id = task.id
        self._limit = limit
        self._left = limit - store.steps(task.id)
        self._closed = False
        self._lab = lab
        self._copies: set[SealedCopy] = set()

    async def progress(self, text: str) -> None:
        self._step()
        self._store.progress(self._task_id, text)
        await asyncio.sleep(0)

    async def post(self, finding: NewFinding) -> None:
        self._step()
        self._store.post(self._task_id, finding)
        await asyncio.sleep(0)

    @asynccontextmanager
    async def copy(self, purpose: str) -> AsyncGenerator[SealedCopy]:
        if self._lab is None:
            raise NoCopies("no sealed copies are connected")
        self._step()
        async with self._lab.copy(self._task.job_id, purpose, self._copy_event) as copy:
            if self._closed:
                raise asyncio.CancelledError
            self._copies.add(copy)
            try:
                yield copy
            finally:
                self._copies.discard(copy)

    def give_up(self, why: str) -> None:
        self.why = why
        self.gave_up.set()
        self.close()

    def close(self) -> None:
        """Also deletes this run's copies, so a helper that ignores a cancel keeps none."""
        self._closed = True
        self.cancelled.set()
        if self._lab:
            for copy in self._copies:
                self._lab.release(copy)

    def _copy_event(self, kind: str, sprite: str, seconds: float) -> None:
        if not self._store.db.closing:
            self._store.copy_event(self._task_id, kind, sprite, seconds)

    def _step(self) -> None:
        if not self._closed and self._left <= 0:
            self.give_up(f"reached the step limit of {self._limit}")
        if self._closed:
            raise asyncio.CancelledError
        self._left -= 1


def _checked(value: object) -> Outcome:
    if isinstance(value, Done | Question | Failed):
        return value
    return Failed(why="the helper returned something unexpected")


async def _call(helper: Helper, task: Task, notes: list[Finding], run: HelperRun) -> Outcome:
    """Nothing a helper raises or returns gets past here."""
    try:
        return _checked(await helper.run(task, notes, run))
    except asyncio.CancelledError:
        raise
    except BaseException as error:
        return Failed(why=clean(f"{type(error).__name__}: {error}"))


async def _end(work: asyncio.Task[Outcome]) -> None:
    """Cancel a helper, again if it swallows the cancel, and give up after half a second."""
    try:
        for _ in range(5):
            if work.done():
                return
            work.cancel()
            await asyncio.wait({work}, timeout=0.1)
    finally:
        if not work.done():
            work.cancel()
            _abandoned.add(work)
            work.add_done_callback(_abandoned.discard)


async def _watch(work: asyncio.Task[Outcome], run: HelperRun, limits: Limits) -> Outcome:
    trip = asyncio.create_task(run.gave_up.wait())
    try:
        done, _ = await asyncio.wait(
            {work, trip}, timeout=limits.seconds_per_task, return_when=asyncio.FIRST_COMPLETED
        )
        if run.gave_up.is_set():
            return Failed(why=run.why)
        if work not in done:
            return Failed(why=f"reached the time limit of {limits.seconds_per_task:g} seconds")
        if work.cancelled():
            return Failed(why="the helper was cancelled")
        return work.result()
    finally:
        run.close()
        trip.cancel()
        await _end(work)


async def run_task(
    store: Store,
    slots: FairSlots,
    limits: Limits,
    helper: Helper,
    job_id: str,
    task_id: str,
    live: set[HelperRun],
    lab: Lab | None = None,
) -> None:
    await slots.acquire(job_id)
    try:
        task, notes = store.start_task(task_id)
        run = HelperRun(store, task, limits.steps_per_task, lab)
        live.add(run)
        try:
            work = asyncio.create_task(_call(helper, task, notes, run))
            outcome = await _watch(work, run, limits)
        finally:
            live.discard(run)
        try:
            store.finish_task(task_id, outcome)
        except Exception as error:
            why = clean(f"the helper's answer could not be saved: {error}")
            store.finish_task(task_id, Failed(why=why))
    finally:
        slots.release(job_id)
