"""The scripted team the demo runs: scout looks, builder builds on it, breaker tries the result."""

import asyncio
from collections.abc import Sequence

from orbit.interfaces import Helper, Tools
from orbit.models import (
    Brief,
    Decision,
    Done,
    Finding,
    FindingKind,
    JobView,
    NewFinding,
    Next,
    Outcome,
    Question,
    Role,
    Task,
    TaskSpec,
)

from .scripted import Scripted


async def scout(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    await tools.progress("looking around")
    await asyncio.sleep(0.1)
    fact = f"the hard part of '{task.brief.goal}' is empty input"
    await tools.post(NewFinding(text=fact, evidence="scripted"))
    return Done(result="one thing to watch for", reasoning="kept by the scout")


async def builder(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    if "tidy" in task.brief.goal and not task.answers:
        return Question(text="Should names stay lower case?")
    await tools.progress(f"building with {len(notes)} finding(s) from the coordinator")
    await asyncio.sleep(0.1)
    choice = f", answer: {task.answers[-1].answer}" if task.answers else ""
    return Done(result=f"a first version{choice}", reasoning="private to the builder")


async def breaker(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    await tools.progress(f"attacking: {notes[0].text}")
    await asyncio.sleep(0.1)
    return Done(result="it survived empty input")


def _task(helper: Role, goal: str, notes: Sequence[Finding]) -> TaskSpec:
    brief = Brief(goal=goal, bring_back="a short answer", stop_when="you have one")
    return TaskSpec(key=helper, helper=helper, brief=brief, notes=tuple(n.id for n in notes))


class Team:
    """The coordinator: it alone decides which finding goes to whom."""

    async def plan(self, job: JobView) -> Sequence[TaskSpec]:
        return [_task(Role.SCOUT, job.request, [])]

    async def after_round(self, job: JobView, findings: Sequence[Finding]) -> Sequence[TaskSpec]:
        if job.round == 1:
            useful = [f for f in findings if f.kind == FindingKind.NOTE]
            return [_task(Role.BUILDER, job.request, useful)]
        if job.round == 2:
            results = [f for f in findings if f.kind == FindingKind.RESULT]
            return [_task(Role.BREAKER, job.request, results)]
        return []

    async def decide(self, job: JobView) -> Decision:
        return Decision(next=Next.ASK_OWNER, summary=f"'{job.request}' is ready to keep")


HELPERS: dict[Role, Helper] = {
    Role.SCOUT: Scripted(scout),
    Role.BUILDER: Scripted(builder),
    Role.BREAKER: Scripted(breaker),
}
