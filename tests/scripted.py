"""Stand-ins for the AI helpers and coordinator. They follow a script and nothing else."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from orbit.config import Limits
from orbit.engine import Engine
from orbit.interfaces import Helper, Tools
from orbit.models import (
    Brief,
    Decision,
    Done,
    Finding,
    JobView,
    Next,
    Outcome,
    Role,
    Task,
    TaskSpec,
)
from orbit.states import JobState

Script = Callable[[Task, Sequence[Finding], Tools], Awaitable[Outcome]]


class Scripted:
    def __init__(self, script: Script) -> None:
        self.script = script

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        return await self.script(task, notes, tools)


async def succeed(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    return Done(result=f"{task.helper} finished {task.key}")


async def hang(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


def spec(
    key: str,
    helper: Role = Role.SCOUT,
    depends_on: tuple[str, ...] = (),
    notes: tuple[int, ...] = (),
) -> TaskSpec:
    brief = Brief(goal=f"goal of {key}", bring_back="an answer", stop_when="you have it")
    return TaskSpec(key=key, helper=helper, brief=brief, depends_on=depends_on, notes=notes)


class Rounds:
    """A coordinator that runs fixed rounds. A task's notes can be chosen from earlier findings."""

    def __init__(self, *rounds: Callable[[JobView], Sequence[TaskSpec]]) -> None:
        self.rounds = rounds

    async def plan(self, job: JobView) -> Sequence[TaskSpec]:
        return self.rounds[0](job) if self.rounds else ()

    async def after_round(self, job: JobView, findings: Sequence[Finding]) -> Sequence[TaskSpec]:
        return self.rounds[job.round](job) if job.round < len(self.rounds) else ()

    async def decide(self, job: JobView) -> Decision:
        return Decision(next=Next.ASK_OWNER, summary="ready")


def one_round(*specs: TaskSpec) -> Rounds:
    return Rounds(lambda job: specs)


def make_engine(
    path: Path,
    coordinator: Rounds,
    limits: Limits | None = None,
    **scripts: Script,
) -> Engine:
    helpers: dict[Role, Helper] = {role: Scripted(scripts.get(role, succeed)) for role in Role}
    return Engine(path, coordinator, helpers, limits or Limits())


async def until(check: Callable[[], bool]) -> None:
    # Some tests run real programs, and a busy machine is several times slower.
    async with asyncio.timeout(30):
        while not check():  # noqa: ASYNC110 - polls state that has no event
            await asyncio.sleep(0.005)


async def reach(engine: Engine, job_id: str, *states: JobState) -> JobView:
    await until(lambda: engine.job(job_id).state in states)
    return engine.job(job_id)
