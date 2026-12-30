"""Runs one helper on one task, inside its limits."""

import asyncio

from orbit.config import Limits
from orbit.interfaces import Helper
from orbit.models import Done, Failed, Finding, NewFinding, Outcome, Question, Task
from orbit.slots import FairSlots
from orbit.store import Store

# Helpers that ignored every cancel. They are kept referenced and can no longer write.
_abandoned: set[asyncio.Task[Outcome]] = set()


def clean(text: str) -> str:
    """Make any error text safe to save."""
    return text.encode("utf-8", "replace").decode()[:500]


class HelperRun:
    """The tools one helper is given. Once closed, it can write nothing."""

    def __init__(self, store: Store, task_id: str, limit: int) -> None:
        self.cancelled = asyncio.Event()
        self.over_limit = asyncio.Event()
        self._store = store
        self._task_id = task_id
        self._left = limit - store.steps(task_id)
        self._closed = False

    async def progress(self, text: str) -> None:
        self._step()
        self._store.progress(self._task_id, text)
        await asyncio.sleep(0)

    async def post(self, finding: NewFinding) -> None:
        self._step()
        self._store.post(self._task_id, finding)
        await asyncio.sleep(0)

    def close(self) -> None:
        self._closed = True
        self.cancelled.set()

    def _step(self) -> None:
        if not self._closed and self._left <= 0:
            self.over_limit.set()
            self.close()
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
    trip = asyncio.create_task(run.over_limit.wait())
    try:
        done, _ = await asyncio.wait(
            {work, trip}, timeout=limits.seconds_per_task, return_when=asyncio.FIRST_COMPLETED
        )
        if run.over_limit.is_set():
            return Failed(why=f"reached the step limit of {limits.steps_per_task}")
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
) -> None:
    await slots.acquire(job_id)
    try:
        task, notes = store.start_task(task_id)
        run = HelperRun(store, task_id, limits.steps_per_task)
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
