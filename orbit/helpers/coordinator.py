"""The simple coordinator: Scout if facts are needed, then Builder, then Breaker.

It is replaced in a later step, so it keeps no state between calls.
"""

from collections.abc import Sequence

from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.helpers.common import instructions
from orbit.helpers.results import Built, Verdict
from orbit.memory.memory import Memory
from orbit.models import (
    Brief,
    Decision,
    Finding,
    FindingKind,
    JobView,
    Next,
    Role,
    TaskSpec,
)
from orbit.states import TaskState


class Needs(BaseModel):
    needs_facts: bool


def _builder(job: JobView, remembered: tuple[str, ...], notes: tuple[int, ...] = ()) -> TaskSpec:
    brief = Brief(
        goal=job.request,
        bring_back="a program whose checks pass",
        stop_when="the checks pass or the tries run out",
        remembered=remembered,
    )
    return TaskSpec(key="build", helper=Role.BUILDER, brief=brief, notes=notes)


def _result(job: JobView, key: str) -> Finding | None:
    """What a task handed on, if it finished."""
    for task in job.tasks:
        if task.key == key and task.state == TaskState.DONE:
            return next(
                f for f in job.findings if f.task_id == task.id and f.kind == FindingKind.RESULT
            )
    return None


class SimpleCoordinator:
    def __init__(self, brain: Brain, memory: Memory | None = None) -> None:
        self.brain = brain
        self.memory = memory

    async def plan(self, job: JobView) -> Sequence[TaskSpec]:
        remembered = await self._remember(job)
        model = self.brain.model(job.id, Who.ORBIT)
        needs = (
            await model.ask(f"The job: {job.request}", Needs, system=instructions("orbit"))
        ).value
        if not needs.needs_facts:
            return (_builder(job, remembered),)
        brief = Brief(
            goal=job.request,
            bring_back="the facts, with links",
            stop_when="you have them",
            remembered=remembered,
        )
        return (TaskSpec(key="scout", helper=Role.SCOUT, brief=brief),)

    async def after_round(self, job: JobView, findings: Sequence[Finding]) -> Sequence[TaskSpec]:
        keys = {task.key for task in job.tasks}
        if "build" not in keys:
            facts = _result(job, "scout")
            if facts is None:
                return ()
            scout = next(task for task in job.tasks if task.key == "scout")
            return (_builder(job, scout.brief.remembered, (facts.id,)),)
        built = _result(job, "build")
        if "break" in keys or built is None:
            return ()
        # No memory for the Breaker: a lesson could carry the Builder's thinking to it.
        brief = Brief(goal=job.request, bring_back="a verdict", stop_when="you have attacked it")
        return (TaskSpec(key="break", helper=Role.BREAKER, brief=brief, notes=(built.id,)),)

    async def decide(self, job: JobView) -> Decision:
        built, attacked = _result(job, "build"), _result(job, "break")
        if built and attacked:
            program = Built.model_validate_json(built.text)
            verdict = Verdict.model_validate_json(attacked.text)
            proof = f"{built.evidence}; {attacked.evidence}"
            if verdict.held:
                return Decision(next=Next.DONE, summary=f"{program.output.strip()}\n({proof})")
            return Decision(
                next=Next.FAILED, summary=f"the Breaker broke it: {verdict.output[:300]} ({proof})"
            )
        why = next((f"{t.key}: {t.why or 'failed'}" for t in job.tasks if t.state != "done"), "")
        return Decision(next=Next.FAILED, summary=why or "nothing was built")

    async def _remember(self, job: JobView) -> tuple[str, ...]:
        if self.memory is None:
            return ()
        found = await self.memory.recall(job.request)
        if found.off:
            self.brain.store.job_event(job.id, "memory_off")
            return ()
        for record in found.records:
            self.brain.store.job_event(
                job.id, "memory_used", memory=record.id, type=record.kind, text=record.text
            )
        return tuple(
            f"[{r.kind}, {'proven' if r.proven else 'only said'}] {r.text}" for r in found.records
        )
