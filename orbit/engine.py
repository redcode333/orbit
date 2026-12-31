"""Drives every job through planning, rounds of work and the decision."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextvars import copy_context
from functools import partial
from pathlib import Path

from orbit.brain.brain import Brain
from orbit.config import Limits
from orbit.db import Database
from orbit.events import follow
from orbit.interfaces import Coordinator, Helper, Lab, Learner
from orbit.lock import FileLock
from orbit.models import (
    Decision,
    Event,
    Failed,
    FindingKind,
    JobView,
    Next,
    Question,
    Role,
    TaskSpec,
)
from orbit.runner import HelperRun, clean, run_task
from orbit.slots import FairSlots
from orbit.states import FINISHED_TASKS, JobState, TaskState
from orbit.store import Receipt, Store
from orbit.visitor import VISITOR
from orbit.why import why_failed

log = logging.getLogger("orbit")


class CoordinatorFailed(Exception):
    pass


def for_coordinator(job: JobView) -> JobView:
    """Of the Builder's words, the coordinator gets the result only.

    Its notes, questions and failure messages could carry its reasoning into the Breaker's brief.
    """
    tasks = tuple(
        task.model_copy(update={"why": None, "question": None})
        if task.helper == Role.BUILDER
        else task
        for task in job.tasks
    )
    findings = tuple(
        finding
        for finding in job.findings
        if finding.helper != Role.BUILDER or finding.kind == FindingKind.RESULT
    )
    return job.model_copy(update={"tasks": tasks, "findings": findings})


class Engine:
    def __init__(
        self,
        path: Path,
        coordinator: Coordinator,
        helpers: Mapping[Role, Helper],
        limits: Limits,
        lab: Lab | None = None,
        brain: Brain | None = None,
        learner: Learner | None = None,
    ) -> None:
        self.coordinator = coordinator
        self.helpers = helpers
        self.limits = limits
        self.lab = lab
        # Called with a job the owner agreed to. Says what was done, or nothing.
        self.on_yes: Callable[[JobView], Awaitable[str | None]] | None = None
        self.learner = learner
        self._learning: set[asyncio.Task[None]] = set()
        # Taken first: recovery below would stop the jobs of an engine that is still running.
        self._lock = FileLock(path.with_name(path.name + ".lock"))
        self._db = Database(path)
        self._store = Store(self._db)
        self._slots = FairSlots(limits.max_running_helpers, limits.max_running_per_job)
        self._drivers: dict[str, asyncio.Task[None]] = {}
        self._wake: dict[str, asyncio.Event] = {}
        self._live: dict[str, set[HelperRun]] = {}
        if brain:
            brain.attach(self._store)
        self._store.recover()

    # Reading

    def job(self, job_id: str) -> JobView:
        return self._store.job(job_id)

    def jobs(self) -> list[JobView]:
        return self._store.jobs()

    def events(self, after: int = 0) -> list[Event]:
        return self._store.events(after)

    def last_event(self) -> int:
        return self._store.last_event()

    def receipts(self, job_id: str) -> list[Receipt]:
        return self._store.receipts(job_id)

    def follow(self, after: int, keepalive: float = 15) -> AsyncIterator[Event | None]:
        return follow(self._store, after, keepalive)

    # What the owner does

    def whose(self, job_id: str) -> str:
        """The visitor who asked, or empty for the owner."""
        return self._store.whose(job_id)

    def add_talk(self, words: str, answer: str) -> None:
        self._store.add_talk(words, answer)

    def chats(self) -> list[dict[str, str]]:
        return self._store.chats()

    def jobs_of(self, visitor: str) -> list[JobView]:
        return self._store.jobs_of(visitor)

    def job_events(self, job_id: str) -> list[Event]:
        return self._store.job_events(job_id)

    def visits_today(self, visitor: str = "", origin: str = "") -> int:
        return self._store.visits_today(visitor, origin)

    def submit(self, request: str, visitor: str = "", origin: str = "", given: str = "") -> JobView:
        job_id = self._store.create_job(request, visitor, origin, given)
        if self.lab:
            self.lab.wake()
        self._wake[job_id] = asyncio.Event()
        self._live[job_id] = set()
        context = copy_context()
        context.run(VISITOR.set, visitor)
        driver = asyncio.create_task(self._drive(job_id), context=context)
        self._drivers[job_id] = driver
        driver.add_done_callback(lambda _: self._forget(job_id))
        return self.job(job_id)

    def answer(self, job_id: str, text: str, task_id: str | None = None) -> None:
        self._store.answer(job_id, text, task_id)
        if wake := self._wake.get(job_id):
            wake.set()

    def approve(self, job_id: str) -> bool:
        """True if this call is what approved it."""
        if self._store.state(job_id) != JobState.WAITING_FOR_YOU:
            return False
        self._store.move_job(job_id, JobState.DONE)
        return True

    async def yes(self, job_id: str) -> bool:
        """The owner's Yes. Whatever was waiting for it is done once, and said."""
        if not self.approve(job_id):
            return False
        if self.on_yes and (said := await self.on_yes(self.job(job_id))):
            self._store.job_event(job_id, "written", text=said)
        return True

    def reject(self, job_id: str) -> bool:
        if self._store.state(job_id) != JobState.WAITING_FOR_YOU:
            return False
        return self._store.end_job(job_id, JobState.STOPPED, "you rejected it")

    async def stop(self, job_id: str) -> bool:
        for run in self._live.get(job_id, ()):
            run.close()
        stopped = self._store.end_job(job_id, JobState.STOPPED, "you stopped it")
        if stopped and (driver := self._drivers.get(job_id)):
            driver.cancel()
            await asyncio.wait({driver}, timeout=0.9)
        return stopped

    async def close(self) -> None:
        """Shut down without finishing jobs. The next start marks them stopped."""
        for runs in self._live.values():
            for run in runs:
                run.close()
        drivers = set(self._drivers.values())
        for driver in drivers:
            driver.cancel()
        if drivers:
            await asyncio.wait(drivers, timeout=1)
        # A finished job is given a little time to be written to memory.
        if self._learning:
            _, late = await asyncio.wait(self._learning, timeout=15)
            for task in late:
                task.cancel()
        self._db.close()
        self._lock.release()

    # Driving a job

    def _forget(self, job_id: str) -> None:
        self._drivers.pop(job_id, None)
        self._wake.pop(job_id, None)
        self._live.pop(job_id, None)

    async def _ask[T](self, call: Awaitable[T]) -> T:
        try:
            async with asyncio.timeout(self.limits.seconds_per_coordinator_call):
                return await call
        except asyncio.CancelledError:
            raise
        except BaseException as error:
            raise CoordinatorFailed(f"{type(error).__name__}: {error}") from error

    async def _after(self, rounds: int, view: JobView) -> Sequence[TaskSpec] | Question | Decision:
        keys = {task.id for task in view.tasks if task.round == rounds}
        found = tuple(f for f in view.findings if f.task_id in keys)
        return await self.coordinator.after_round(view, found)

    async def _plan(
        self,
        job_id: str,
        step: Callable[[JobView], Awaitable[Sequence[TaskSpec] | Question | Decision]],
    ) -> Sequence[TaskSpec] | Decision:
        """One coordinator step, asking the owner as often as it wants to."""
        while True:
            planned = await self._ask(step(for_coordinator(self.job(job_id))))
            if not isinstance(planned, Question):
                return planned
            state = self._store.state(job_id)
            wake = self._wake[job_id]
            wake.clear()
            self._store.ask_owner(job_id, planned.text)
            await wake.wait()
            self._store.move_job(job_id, state)

    async def _drive(self, job_id: str) -> None:
        try:
            self._store.move_job(job_id, JobState.PLANNING)
            specs = await self._plan(job_id, self.coordinator.plan)
            rounds = 0
            while not isinstance(specs, Decision) and specs and rounds < self.limits.rounds_per_job:
                self._store.add_tasks(job_id, specs)
                rounds += 1
                await self._run_round(job_id)
                self._store.move_job(job_id, JobState.CHECKING)
                specs = await self._plan(job_id, partial(self._after, rounds))
            if not rounds:
                self._store.move_job(job_id, JobState.CHECKING)
            if isinstance(specs, Decision):
                decision = specs
            else:
                final = for_coordinator(self.job(job_id))
                decision = await self._ask(self.coordinator.decide(final))
            match decision.next:
                case Next.ASK_OWNER:
                    self._store.move_job(job_id, JobState.WAITING_FOR_YOU, decision.summary)
                case Next.DONE:
                    self._store.move_job(job_id, JobState.DONE, decision.summary)
                case Next.FAILED:
                    why = why_failed(self.job(job_id), decision.summary)
                    self._store.move_job(job_id, JobState.FAILED, why=why)
            self._learn(job_id)
        except Exception as error:
            log.exception("job %s failed", job_id)
            self._store.end_job(job_id, JobState.FAILED, clean(str(error)))

    def _learn(self, job_id: str) -> None:
        """In the background, so that nobody waits for the memory."""
        if self.learner is None:
            return
        task = asyncio.create_task(self._learn_from(self.learner, self.job(job_id)))
        self._learning.add(task)
        task.add_done_callback(self._learning.discard)

    async def _learn_from(self, learner: Learner, job: JobView) -> None:
        try:
            await learner.learn(job)
        except Exception:
            log.exception("could not learn from job %s", job.id)

    def _cut(self, job_id: str, helper: Role) -> None:
        """One of them succeeded long ago, so the job does not wait for the rest."""
        for run in list(self._live.get(job_id, ())):
            if run.helper == helper:
                run.give_up("too slow: others of its kind finished long ago")

    async def _run_round(self, job_id: str) -> None:
        wake = self._wake[job_id]
        runners: dict[str, asyncio.Task[None]] = {}
        timers: dict[Role, asyncio.TimerHandle] = {}
        loop = asyncio.get_running_loop()
        try:
            while True:
                wake.clear()
                for runner in runners.values():
                    if runner.done() and (error := runner.exception()):
                        raise error
                tasks = self._store.tasks(job_id)
                if all(task.state in FINISHED_TASKS for task in tasks):
                    return
                newest = max(task.round for task in tasks)
                for task in tasks:
                    done = task.state == TaskState.DONE and task.round == newest
                    if done and task.helper not in timers:
                        seconds = self.limits.straggler_seconds
                        cut = partial(self._cut, job_id, task.helper)
                        timers[task.helper] = loop.call_later(seconds, cut)
                states = {task.key: task.state for task in tasks}
                for task in tasks:
                    runner = runners.get(task.id)
                    if task.state != TaskState.PENDING or (runner and not runner.done()):
                        continue
                    needs = {states[key] for key in task.depends_on}
                    if needs & {TaskState.FAILED, TaskState.STOPPED}:
                        why = "a task it depends on failed"
                        self._store.finish_task(task.id, Failed(why=why))
                        wake.set()
                    elif needs <= {TaskState.DONE}:
                        runner = asyncio.create_task(
                            run_task(
                                self._store,
                                self._slots,
                                self.limits,
                                self.helpers[task.helper],
                                job_id,
                                task.id,
                                self._live[job_id],
                                self.lab,
                            )
                        )
                        runner.add_done_callback(lambda _: wake.set())
                        runners[task.id] = runner
                await wake.wait()
        finally:
            for timer in timers.values():
                timer.cancel()
            for runner in runners.values():
                runner.cancel()
            await asyncio.gather(*runners.values(), return_exceptions=True)
