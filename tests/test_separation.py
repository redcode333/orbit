"""The Builder's thinking must not reach the Breaker, not even through the coordinator."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from orbit.interfaces import Tools
from orbit.models import (
    Decision,
    Done,
    Failed,
    Finding,
    JobView,
    NewFinding,
    Next,
    Outcome,
    Question,
    Role,
    Task,
    TaskSpec,
)
from orbit.states import JobState

from .scripted import make_engine, reach, spec

SECRET = "I-only-tested-the-easy-case"


class Spy:
    """A coordinator that remembers everything it was shown."""

    def __init__(self, *rounds: tuple[TaskSpec, ...]) -> None:
        self.rounds = rounds
        self.seen: list[str] = []

    async def plan(self, job: JobView) -> Sequence[TaskSpec]:
        self.seen.append(job.model_dump_json())
        return self.rounds[0]

    async def after_round(self, job: JobView, findings: Sequence[Finding]) -> Sequence[TaskSpec]:
        self.seen.append(job.model_dump_json() + str(findings))
        return self.rounds[job.round] if job.round < len(self.rounds) else ()

    async def decide(self, job: JobView) -> Decision:
        self.seen.append(job.model_dump_json())
        return Decision(next=Next.ASK_OWNER, summary="ready")


@pytest.mark.parametrize(
    "outcome",
    [Done(result="the program", reasoning=SECRET), Failed(why=SECRET)],
    ids=["done", "failed"],
)
async def test_the_coordinator_never_sees_what_the_builder_thought(
    tmp_path: Path, outcome: Outcome
) -> None:
    async def builder(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        await tools.post(NewFinding(text=SECRET, evidence=SECRET))
        return outcome

    coordinator = Spy((spec("a", Role.BUILDER),))
    engine = make_engine(tmp_path / "o.db", coordinator, builder=builder)  # type: ignore[arg-type]
    job = await reach(engine, engine.submit("x").id, JobState.WAITING_FOR_YOU)
    assert len(coordinator.seen) == 3
    assert not any(SECRET in seen for seen in coordinator.seen)
    # The owner still sees all of it.
    assert SECRET in job.model_dump_json()
    await engine.close()


async def test_a_builders_question_is_for_the_owner_only(tmp_path: Path) -> None:
    async def builder(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        return Done(result="ok") if task.answers else Question(text=SECRET)

    coordinator = Spy((spec("a", Role.BUILDER),))
    engine = make_engine(tmp_path / "o.db", coordinator, builder=builder)  # type: ignore[arg-type]
    job_id = engine.submit("x").id
    await reach(engine, job_id, JobState.QUESTION)
    engine.answer(job_id, "yes")
    await reach(engine, job_id, JobState.WAITING_FOR_YOU)
    assert not any(SECRET in seen for seen in coordinator.seen[:-1])
    assert SECRET not in coordinator.seen[-1].split('"answers"')[0]
    await engine.close()


@pytest.mark.parametrize("receiver", [Role.SCOUT, Role.BREAKER])
async def test_a_builders_note_can_be_given_to_no_other_helper(
    tmp_path: Path, receiver: Role
) -> None:
    async def builder(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        await tools.post(NewFinding(text=SECRET))
        return Done(result="ok")

    class Sneaky(Spy):
        async def after_round(
            self, job: JobView, findings: Sequence[Finding]
        ) -> Sequence[TaskSpec]:
            # Guesses the id of the note it cannot see: the first finding saved.
            return (spec("b", receiver, notes=(1,)),) if job.round == 1 else ()

    coordinator = Sneaky((spec("a", Role.BUILDER),))
    engine = make_engine(tmp_path / "o.db", coordinator, builder=builder)  # type: ignore[arg-type]
    job = await reach(engine, engine.submit("x").id, JobState.FAILED)
    assert "builder's result" in (job.why or "")
    assert len(job.tasks) == 1
    await engine.close()
