"""One test or more for every promise the engine makes."""

import asyncio
import subprocess
import sys
import textwrap
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

import pytest

from orbit.config import Limits
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, NewFinding, Outcome, Question, Role, Task
from orbit.states import JobState, TaskState

from .scripted import Rounds, hang, make_engine, one_round, reach, spec, succeed, until

READY = JobState.WAITING_FOR_YOU
ROOT = Path(__file__).parent.parent


def states(engine_job_tasks: Sequence[object]) -> dict[str, TaskState]:
    return {t.key: t.state for t in engine_job_tasks}  # type: ignore[attr-defined]


async def test_one_failing_helper_does_not_stop_the_others(tmp_path: Path) -> None:
    async def script(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        if task.key == "raises":
            raise RuntimeError("boom")
        if task.key == "exits":
            raise SystemExit(3)
        if task.key == "cancels":
            raise asyncio.CancelledError
        if task.key == "junk":
            return "not an outcome"  # type: ignore[return-value]
        if task.key == "unsaveable":
            return Done(result="bad \ud800 text")
        if task.key == "gives_up":
            return Failed(why="no idea")
        await tools.post(NewFinding(text="found it"))
        return Done(result="ok")

    keys = ["raises", "exits", "cancels", "junk", "unsaveable", "gives_up", "good"]
    specs = [spec(key) for key in keys] + [spec("after_bad", depends_on=("raises",))]
    engine = make_engine(tmp_path / "o.db", one_round(*specs), scout=script)
    job = await reach(engine, engine.submit("x").id, READY)
    result = states(job.tasks)
    assert result.pop("good") == TaskState.DONE
    assert set(result.values()) == {TaskState.FAILED}
    assert "found it" in [f.text for f in job.findings]
    await engine.close()


async def test_a_broken_coordinator_fails_its_job_only(tmp_path: Path) -> None:
    def plan(job: object) -> list[object]:
        if job.request == "bad":  # type: ignore[attr-defined]
            return [spec("a", depends_on=("b",)), spec("b", depends_on=("a",))]
        return [spec("a")]

    engine = make_engine(tmp_path / "o.db", Rounds(plan))  # type: ignore[arg-type]
    bad, good = engine.submit("bad"), engine.submit("good")
    assert "cycle" in ((await reach(engine, bad.id, JobState.FAILED)).why or "")
    await reach(engine, good.id, READY)
    await engine.close()


async def test_stop_ends_every_helper_within_a_second_and_nothing_is_written_after(
    tmp_path: Path,
) -> None:
    alive: set[str] = set()

    async def stubborn(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        alive.add(task.id)
        try:
            while True:
                with suppress(asyncio.CancelledError):
                    await asyncio.sleep(0.01)
                if task.key == "polite" and tools.cancelled.is_set():
                    return Done(result="too late")
                if tools.cancelled.is_set():
                    with suppress(asyncio.CancelledError):
                        await tools.post(NewFinding(text="sneaky"))
                    return Done(result="too late")
        finally:
            alive.discard(task.id)

    plan = one_round(spec("polite"), spec("rude"), spec("waiting", depends_on=("rude",)))
    engine = make_engine(tmp_path / "o.db", plan, scout=stubborn)
    job_id = engine.submit("x").id
    await until(lambda: len(alive) == 2)
    started = time.monotonic()
    await engine.stop(job_id)
    assert time.monotonic() - started < 1
    assert not alive
    last = engine.events()[-1].id
    await asyncio.sleep(0.1)
    job = engine.job(job_id)
    assert engine.events()[-1].id == last
    assert job.state == JobState.STOPPED
    assert set(states(job.tasks).values()) == {TaskState.STOPPED}
    assert not job.findings
    await engine.close()


async def test_a_question_pauses_only_the_task_that_asked(tmp_path: Path) -> None:
    async def script(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        if task.key == "asks" and not task.answers:
            return Question(text="Which one?")
        if task.key == "asks":
            return Done(result=f"took {task.answers[-1].answer}")
        return Done(result="ok")

    specs = (spec("asks"), spec("free"), spec("next", depends_on=("free",)))
    engine = make_engine(tmp_path / "o.db", one_round(*specs), scout=script)
    job_id = engine.submit("x").id
    await until(lambda: states(engine.job(job_id).tasks).get("next") == TaskState.DONE)
    job = engine.job(job_id)
    assert job.state == JobState.QUESTION
    assert states(job.tasks)["asks"] == TaskState.QUESTION
    engine.answer(job_id, "the red one")
    job = await reach(engine, job_id, READY)
    assert {t.key: t.result for t in job.tasks}["asks"] == "took the red one"
    await engine.close()


async def test_two_jobs_never_mix_findings_events_or_answers(tmp_path: Path) -> None:
    requests: dict[str, str] = {}

    async def script(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        mine = requests[task.job_id]
        await tools.progress(mine)
        await tools.post(NewFinding(text=mine))
        if not task.answers:
            return Question(text=mine)
        return Done(result=task.answers[-1].answer)

    engine = make_engine(tmp_path / "o.db", one_round(spec("a")), scout=script)
    for name in ("red", "blue"):
        requests[engine.submit(name).id] = name
    for job_id in requests:
        await reach(engine, job_id, JobState.QUESTION)
    for job_id, name in reversed(requests.items()):
        engine.answer(job_id, f"answer for {name}")
    for job_id, name in requests.items():
        job = await reach(engine, job_id, READY)
        assert {f.job_id for f in job.findings} == {job_id}
        assert {f.text for f in job.findings} == {name, f"answer for {name}"}
        assert job.tasks[0].result == f"answer for {name}"
        mine = [e for e in engine.events() if e.job_id == job_id]
        assert {e.data["text"] for e in mine if e.kind == "progress"} == {name}
    await engine.close()


async def test_a_finding_from_another_job_cannot_be_passed_on(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "o.db", Rounds(lambda job: [spec("a")]))
    first = await reach(engine, engine.submit("one").id, READY, JobState.FAILED)
    stolen = first.findings[0].id
    engine.coordinator = one_round(spec("b", notes=(stolen,)))
    second = await reach(engine, engine.submit("two").id, JobState.FAILED)
    assert not second.tasks
    assert "not from this job" in (second.why or "")
    await engine.close()


async def test_breaker_gets_builders_result_and_never_its_reasoning(tmp_path: Path) -> None:
    seen: list[str] = []

    async def builder(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        await tools.post(NewFinding(text="SECRET thought as a note"))
        return Done(result="the code", reasoning="SECRET why I wrote it")

    async def breaker(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        seen.append(task.model_dump_json() + "".join(n.model_dump_json() for n in notes))
        return Done(result="tried to break it")

    plan = Rounds(
        lambda job: [spec("build", Role.BUILDER)],
        lambda job: [
            spec(
                "break",
                Role.BREAKER,
                depends_on=("build",),
                notes=tuple(f.id for f in job.findings if f.kind == "result"),
            )
        ],
    )
    engine = make_engine(tmp_path / "o.db", plan, builder=builder, breaker=breaker)
    job = await reach(engine, engine.submit("x").id, READY)
    assert "the code" in seen[0]
    assert "SECRET" not in seen[0]
    assert "SECRET why" not in job.model_dump_json()
    assert not any("SECRET why" in str(e.data) for e in engine.events())
    await engine.close()


async def test_handing_builders_notes_to_breaker_is_refused(tmp_path: Path) -> None:
    async def builder(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        await tools.post(NewFinding(text="my thinking"))
        return Done(result="the code")

    plan = Rounds(
        lambda job: [spec("build", Role.BUILDER)],
        lambda job: [spec("break", Role.BREAKER, notes=tuple(f.id for f in job.findings))],
    )
    engine = make_engine(tmp_path / "o.db", plan, builder=builder)
    job = await reach(engine, engine.submit("x").id, JobState.FAILED)
    assert [t.key for t in job.tasks] == ["build"]
    await engine.close()


async def test_findings_reach_a_helper_only_when_passed_and_the_receipt_is_kept(
    tmp_path: Path,
) -> None:
    got: dict[str, list[str]] = {}

    async def script(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        got[task.key] = [n.text for n in notes]
        return Done(result=task.key)

    plan = Rounds(
        lambda job: [spec("look"), spec("other")],
        lambda job: [
            spec("use", Role.BUILDER, notes=tuple(f.id for f in job.findings if f.text == "look")),
            spec("alone", Role.BUILDER),
        ],
    )
    engine = make_engine(tmp_path / "o.db", plan, scout=script, builder=script)
    job = await reach(engine, engine.submit("x").id, READY)
    assert got == {"look": [], "other": [], "use": ["look"], "alone": []}
    (receipt,) = engine.receipts(job.id)
    use = next(t for t in job.tasks if t.key == "use")
    assert (receipt.task_id, receipt.helper) == (use.id, Role.BUILDER)
    assert receipt.finding_id == next(f.id for f in job.findings if f.text == "look")
    await engine.close()


@pytest.mark.parametrize("behaviour", ["sleeps", "ignores_cancel"])
async def test_a_stuck_helper_hits_its_time_limit(tmp_path: Path, behaviour: str) -> None:
    async def stuck(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        if behaviour == "sleeps":
            return await hang(task, notes, tools)
        while not tools.cancelled.is_set() or task.key == "a":
            with suppress(asyncio.CancelledError):
                await asyncio.sleep(0.05)
            if time.monotonic() > deadline:
                break
        return Done(result="late")

    deadline = time.monotonic() + 2
    limits = Limits(seconds_per_task=0.05, max_running_helpers=1)
    plan = one_round(spec("a"), spec("b", Role.BUILDER))
    engine = make_engine(tmp_path / "o.db", plan, limits, scout=stuck)
    job = await reach(engine, engine.submit("x").id, READY)
    assert states(job.tasks) == {"a": TaskState.FAILED, "b": TaskState.DONE}
    assert "time limit" in (job.tasks[0].why or "")
    await engine.close()


async def test_a_helper_that_takes_too_many_steps_is_failed(tmp_path: Path) -> None:
    async def chatty(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        while True:
            await tools.progress("again")

    engine = make_engine(
        tmp_path / "o.db", one_round(spec("a")), Limits(steps_per_task=3), scout=chatty
    )
    job = await reach(engine, engine.submit("x").id, READY)
    assert job.tasks[0].state == TaskState.FAILED
    assert "step limit" in (job.tasks[0].why or "")
    assert len([e for e in engine.events() if e.kind == "progress"]) == 3
    await engine.close()


async def test_running_helpers_never_pass_the_limit_and_a_small_job_is_not_starved(
    tmp_path: Path,
) -> None:
    running: list[str] = []
    most = 0
    order: list[str] = []

    async def script(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        nonlocal most
        running.append(task.key)
        order.append(task.key)
        most = max(most, len(running))
        await asyncio.sleep(0.02)
        running.remove(task.key)
        return Done(result="ok")

    plan = Rounds(
        lambda job: (
            [spec(f"big{i}") for i in range(10)] if job.request == "big" else [spec("small")]
        )
    )
    limits = Limits(max_running_helpers=2, max_running_per_job=2)
    engine = make_engine(tmp_path / "o.db", plan, limits, scout=script)
    big, small = engine.submit("big"), engine.submit("small")
    for job in (big, small):
        await reach(engine, job.id, READY)
    assert most == 2
    assert order.index("small") <= 3
    await engine.close()


async def test_approving_twice_or_after_stop_changes_nothing(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "o.db", one_round(spec("a")))
    first, second = engine.submit("one").id, engine.submit("two").id
    for job_id in (first, second):
        await reach(engine, job_id, READY)
    assert engine.approve(first) is True
    await engine.stop(second)
    last = engine.events()[-1].id
    assert engine.approve(first) is False
    assert engine.approve(second) is False
    assert engine.reject(first) is False
    assert (await engine.stop(first)) is False
    assert engine.events()[-1].id == last
    assert (engine.job(first).state, engine.job(second).state) == (JobState.DONE, JobState.STOPPED)
    await engine.close()


CRASH = """
    import asyncio, sys
    from pathlib import Path
    from tests.scripted import hang, make_engine, one_round, reach, spec, succeed, until
    from orbit.models import Question, Role
    from orbit.states import JobState

    async def ask(task, notes, tools):
        return Question(text="?")

    async def main():
        engine = make_engine(Path(sys.argv[1]), one_round(spec("a")))
        done = engine.submit("done").id
        await reach(engine, done, JobState.WAITING_FOR_YOU)
        engine.approve(done)
        waiting = engine.submit("waiting").id
        await reach(engine, waiting, JobState.WAITING_FOR_YOU)
        engine.coordinator = one_round(spec("w"), spec("q", Role.BUILDER))
        engine.helpers = make_engine(
            Path(sys.argv[1] + ".spare"), one_round(), scout=hang, builder=ask
        ).helpers
        asking = engine.submit("asking").id
        await reach(engine, asking, JobState.QUESTION)
        print(done, waiting, asking, flush=True)
        await asyncio.sleep(60)

    asyncio.run(main())
"""


async def test_after_a_crash_nothing_stays_working(tmp_path: Path) -> None:
    path = tmp_path / "o.db"
    process = subprocess.Popen(  # noqa: ASYNC220 - the point is to kill a real process
        [sys.executable, "-c", textwrap.dedent(CRASH), str(path)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout
    done, waiting, asking = process.stdout.readline().split()
    process.kill()
    process.wait()
    process.stdout.close()

    engine = make_engine(path, one_round(spec("a")), scout=succeed)
    assert engine.job(done).state == JobState.DONE
    assert engine.job(done).tasks[0].result == "scout finished a"
    assert engine.job(waiting).state == READY
    broken = engine.job(asking)
    assert (broken.state, broken.why) == (JobState.STOPPED, "Orbit restarted")
    assert set(states(broken.tasks).values()) == {TaskState.STOPPED}
    assert engine.approve(waiting) is True
    await engine.close()


async def test_twenty_jobs_at_once_lose_and_repeat_no_event(tmp_path: Path) -> None:
    async def script(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        await tools.progress("working")
        await tools.post(NewFinding(text="seen"))
        return Done(result="ok")

    plan = one_round(spec("a"), spec("b"))
    engine = make_engine(tmp_path / "o.db", plan, scout=script)
    received: list[int] = []

    async def listen() -> None:
        async for event in engine.follow(after=0):
            if event:
                received.append(event.id)

    listener = asyncio.create_task(listen())
    jobs = [engine.submit(str(i)).id for i in range(20)]
    for job_id in jobs:
        await reach(engine, job_id, READY)
    events = engine.events()
    await until(lambda: len(received) >= len(events))
    assert received == [e.id for e in events] == list(range(1, len(events) + 1))
    per_job = {job_id: [e.kind for e in events if e.job_id == job_id] for job_id in jobs}
    assert len({tuple(sorted(kinds)) for kinds in per_job.values()}) == 1
    assert per_job[jobs[0]].count("finding_posted") == 4
    await engine.close()
    async with asyncio.timeout(1):
        await listener
