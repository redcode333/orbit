import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import suppress
from pathlib import Path

import pytest

from orbit.config import Limits
from orbit.engine import Engine
from orbit.interfaces import Helper, Tools
from orbit.lab.lab import Lab
from orbit.models import Done, Finding, Outcome, Role, Task
from orbit.states import JobState, TaskState

from .fake_cloud import FakeCloud
from .scripted import Script, Scripted, one_round, reach, spec, succeed, until

COPY_KINDS = ["copy_opened", "copy_sealed", "copy_running", "copy_finished", "copy_deleted"]


@pytest.fixture
def cloud() -> FakeCloud:
    return FakeCloud()


@pytest.fixture
async def lab(cloud: FakeCloud, tmp_path: Path) -> AsyncGenerator[Lab]:
    lab = Lab(cloud, Limits(), lock_folder=tmp_path)
    await lab.start()
    yield lab
    cloud.hold_run.set()
    await lab.close()


def engine_with(path: Path, lab: Lab | None, script: Script, *roles: Role) -> Engine:
    helpers: dict[Role, Helper] = {role: Scripted(succeed) for role in Role}
    helpers |= {role: Scripted(script) for role in roles}
    specs = [spec(f"{role}", role) for role in roles]
    return Engine(path, one_round(*specs), helpers, Limits(), lab)


async def use_a_copy(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    async with tools.copy("try it") as copy:
        report = await copy.run("echo hi", 5)
    return Done(result=report.stdout)


@pytest.mark.parametrize("role", [Role.BUILDER, Role.BREAKER])
async def test_builder_and_breaker_can_use_a_copy(tmp_path: Path, lab: Lab, role: Role) -> None:
    engine = engine_with(tmp_path / "o.db", lab, use_a_copy, role)
    job = await reach(engine, engine.submit("x").id, JobState.WAITING_FOR_YOU)
    assert job.tasks[0].result == "sh -c echo hi"
    await until(lambda: any(e.kind == "copy_deleted" for e in engine.events()))
    events = [e for e in engine.events() if e.kind.startswith("copy_")]
    assert [e.kind for e in events] == COPY_KINDS
    for event in events:
        assert event.job_id == job.id and event.data["helper"] == role
        assert str(event.data["sprite"]).startswith("lab2-orbit-copy-")
        assert isinstance(event.data["seconds"], float)
    await engine.close()


async def test_scout_cannot_open_a_copy(tmp_path: Path, cloud: FakeCloud, lab: Lab) -> None:
    engine = engine_with(tmp_path / "o.db", lab, use_a_copy, Role.SCOUT)
    job = await reach(engine, engine.submit("x").id, JobState.WAITING_FOR_YOU)
    assert job.tasks[0].state == TaskState.FAILED
    assert "scout cannot open copies" in (job.tasks[0].why or "")
    assert not [e for e in engine.events() if e.kind.startswith("copy_")]
    assert all(op != "run" for _, op in cloud.operations)
    await engine.close()


async def test_without_a_lab_only_the_task_that_wanted_one_fails(tmp_path: Path) -> None:
    engine = engine_with(tmp_path / "o.db", None, use_a_copy, Role.BUILDER)
    job = await reach(engine, engine.submit("x").id, JobState.WAITING_FOR_YOU)
    assert "no sealed copies" in (job.tasks[0].why or "")
    await engine.close()


@pytest.mark.parametrize("stubborn", [False, True], ids=["polite", "ignores cancel"])
async def test_stopping_a_job_deletes_its_copies(
    tmp_path: Path, cloud: FakeCloud, lab: Lab, stubborn: bool
) -> None:
    opened: list[str] = []
    release = asyncio.Event()

    async def hold(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        async with tools.copy("try it") as copy:
            opened.append(copy.name)
            while not release.is_set():
                with suppress(asyncio.CancelledError):
                    await release.wait()
                if not stubborn:
                    break
        return Done(result="late")

    engine = engine_with(tmp_path / "o.db", lab, hold, Role.BUILDER)
    job_id = engine.submit("x").id
    await until(lambda: bool(opened))
    async with asyncio.timeout(1):
        await engine.stop(job_id)
    await until(lambda: opened[0] not in cloud.sprites)
    await until(lambda: engine.events()[-1].kind == "copy_deleted")
    release.set()
    await asyncio.sleep(0.01)
    await engine.close()
