import asyncio
from collections.abc import AsyncGenerator
from contextlib import suppress
from pathlib import Path

import pytest

from orbit.config import Limits
from orbit.lab.golden import golden_name, sources
from orbit.lab.lab import Lab, LabError, SealFailed
from orbit.lock import AlreadyRunning

from .fake_cloud import FakeCloud
from .scripted import until

PREFIX = "lab2-orbit-"


def new_lab(cloud: FakeCloud, folder: Path, **limits: float) -> Lab:
    return Lab(cloud, Limits.model_validate(limits), prefix=PREFIX, lock_folder=folder)


@pytest.fixture
def cloud() -> FakeCloud:
    return FakeCloud()


@pytest.fixture
async def lab(cloud: FakeCloud, tmp_path: Path) -> AsyncGenerator[Lab]:
    lab = new_lab(cloud, tmp_path)
    await lab.start()
    yield lab
    cloud.hold_run.set()
    await lab.close()


def spares_ready(cloud: FakeCloud, lab: Lab, count: int) -> bool:
    return lab.spares_ready == count and len(cloud.forks) >= count


async def test_start_builds_a_sealed_golden_sprite_and_three_spares(
    cloud: FakeCloud, lab: Lab
) -> None:
    golden = golden_name(PREFIX)
    await until(lambda: spares_ready(cloud, lab, 3))
    assert cloud.saved[golden] == ["sealed"]
    built = [op for name, op in cloud.operations if name == golden]
    assert built == ["write tmp"] * len(sources()) + ["recipe"]
    for name in cloud.forks:
        assert (name, "prove") in cloud.operations
        assert name in cloud.awake


async def test_the_golden_sprite_is_reused_and_never_runs_a_program(
    cloud: FakeCloud, tmp_path: Path
) -> None:
    for _ in range(2):
        lab = new_lab(cloud, tmp_path)
        await lab.start()
        async with lab.copy("job", "build") as copy:
            await copy.run("true", 5)
        await lab.close()
    golden = golden_name(PREFIX)
    ran = [op for name, op in cloud.operations if name == golden]
    assert ran.count("recipe") == 1 and "run" not in ran
    assert list(cloud.sprites) == [golden]


def test_a_changed_recipe_means_a_new_golden_sprite(monkeypatch: pytest.MonkeyPatch) -> None:
    before = golden_name(PREFIX)
    monkeypatch.setattr("orbit.lab.golden.sources", lambda: {"recipe.sh": b"something else"})
    assert golden_name(PREFIX) != before and before.startswith(f"{PREFIX}golden-")


async def test_a_copy_is_used_once_deleted_and_replaced(cloud: FakeCloud, lab: Lab) -> None:
    await until(lambda: spares_ready(cloud, lab, 3))
    async with lab.copy("job", "build") as copy:
        assert copy.name in cloud.sprites
        await copy.put({"src/a.py": b"print(1)"})
        assert (await copy.run("python3 src/a.py", 5)).stdout == "sh -c python3 src/a.py"
        assert await copy.get("src/a.py") == b"contents"
    await until(lambda: copy.name in cloud.deleted and spares_ready(cloud, lab, 3))
    assert len(cloud.forks) == 3
    with pytest.raises(LabError):
        await copy.run("true", 5)


async def test_a_copy_is_deleted_after_an_error_and_after_a_cancel(
    cloud: FakeCloud, lab: Lab
) -> None:
    names: list[str] = []
    with pytest.raises(RuntimeError):
        async with lab.copy("job", "build") as copy:
            names.append(copy.name)
            raise RuntimeError("boom")

    async def forever() -> None:
        async with lab.copy("job", "build") as copy:
            names.append(copy.name)
            await asyncio.Event().wait()

    task = asyncio.create_task(forever())
    await until(lambda: len(names) == 2)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    await until(lambda: set(names) <= set(cloud.deleted))


async def test_cancelling_while_a_copy_is_being_made_leaves_nothing(
    cloud: FakeCloud, tmp_path: Path
) -> None:
    lab = new_lab(cloud, tmp_path, spare_copies=0)
    await lab.start()

    async def open_one() -> None:
        async with lab.copy("job", "build"):
            await asyncio.Event().wait()

    task = asyncio.create_task(open_one())
    await asyncio.sleep(0)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    await until(lambda: bool(cloud.forked) and not cloud.forks)
    await lab.close()


async def test_nine_copies_overall_and_three_for_one_job(cloud: FakeCloud, lab: Lab) -> None:
    open_now: list[str] = []
    let_go = asyncio.Event()

    async def hold(job: str) -> None:
        async with lab.copy(job, "build"):
            open_now.append(job)
            await let_go.wait()
            open_now.remove(job)

    tasks = [asyncio.create_task(hold(job)) for job in ("a", "b", "c", "d") for _ in range(4)]
    await until(lambda: len(open_now) == 9)
    await asyncio.sleep(0.05)
    assert len(open_now) == 9
    assert max(open_now.count(job) for job in "abcd") <= 3
    assert len(cloud.forks) <= 9
    let_go.set()
    async with asyncio.timeout(5):
        await asyncio.gather(*tasks)
    assert cloud.most_forks <= 9


async def test_spares_that_fail_are_not_forked_again_and_again(
    cloud: FakeCloud, tmp_path: Path
) -> None:
    cloud.results["inside website"] = "open"
    lab = new_lab(cloud, tmp_path)
    await lab.start()
    await asyncio.sleep(0.2)
    assert len(cloud.forked) == 3 and not cloud.forks
    await lab.close()


@pytest.mark.parametrize(
    ("check", "answer"),
    [("inside website", "open"), ("outside outside dns", "unclear"), ("inside watcher", None)],
    ids=["open", "unclear", "missing"],
)
async def test_without_proof_of_the_seal_nothing_runs_and_the_copy_is_deleted(
    cloud: FakeCloud, tmp_path: Path, check: str, answer: str | None
) -> None:
    if answer:
        cloud.results[check] = answer
    else:
        del cloud.results[check]
    lab = new_lab(cloud, tmp_path, spare_copies=0)
    await lab.start()
    with pytest.raises(SealFailed):
        async with lab.copy("job", "build"):
            pytest.fail("a copy without a proven seal was handed out")
    await until(lambda: not cloud.forks)
    assert "run" not in [op for _, op in cloud.operations]
    await lab.close()


async def test_a_fork_without_the_deny_rule_is_refused(cloud: FakeCloud, tmp_path: Path) -> None:
    cloud.fork_policy = []
    lab = new_lab(cloud, tmp_path, spare_copies=0)
    await lab.start()
    with pytest.raises(SealFailed, match="network policy"):
        async with lab.copy("job", "build"):
            pass
    await until(lambda: not cloud.forks)
    await lab.close()


async def test_start_removes_leftovers_and_touches_nothing_else(
    cloud: FakeCloud, tmp_path: Path
) -> None:
    others = ["orbit", "lab-orbit-golden", "lab-orbit-copy-1", "someone-else"]
    leftovers = [f"{PREFIX}copy-dead", f"{PREFIX}golden-old", f"{PREFIX}probe"]
    for name in others + leftovers:
        cloud.sprites[name] = []
    lab = new_lab(cloud, tmp_path, spare_copies=0)
    await lab.start()
    assert set(cloud.sprites) == {*others, golden_name(PREFIX)}
    await lab.close()


async def test_the_regular_sweep_removes_strays_but_not_copies_in_use(
    cloud: FakeCloud, lab: Lab
) -> None:
    async with lab.copy("job", "build") as copy:
        await until(lambda: spares_ready(cloud, lab, 3))
        cloud.sprites[f"{PREFIX}copy-stray"] = []
        await lab.tidy()
        assert f"{PREFIX}copy-stray" not in cloud.sprites
        assert copy.name in cloud.sprites
        assert len(cloud.forks) == 4


async def test_a_delete_that_fails_is_tried_again(cloud: FakeCloud, lab: Lab) -> None:
    async with lab.copy("job", "build") as copy:
        cloud.failing_deletes = 10
    await until(lambda: cloud.failing_deletes < 10)
    cloud.failing_deletes = 0
    await lab.tidy()
    await until(lambda: copy.name not in cloud.sprites)


async def test_releasing_a_job_deletes_its_copies_and_no_others(cloud: FakeCloud, lab: Lab) -> None:
    cloud.hold_run.clear()
    async with lab.copy("a", "build") as mine, lab.copy("b", "build") as other:
        running = asyncio.create_task(mine.run("sleep 100", 200))
        await asyncio.sleep(0.01)
        lab.release_job("a")
        with pytest.raises(LabError):
            async with asyncio.timeout(1):
                await running
        await until(lambda: mine.name not in cloud.sprites)
        assert other.name in cloud.sprites


async def test_events_tell_the_screen_what_happened_to_a_copy(lab: Lab) -> None:
    events: list[tuple[str, str, float]] = []

    def record(kind: str, sprite: str, seconds: float) -> None:
        events.append((kind, sprite, seconds))

    async with lab.copy("job", "build", record) as copy:
        await copy.run("true", 5)
    await until(lambda: len(events) == 5)
    assert [kind for kind, _, _ in events] == [
        "opened",
        "sealed",
        "running",
        "finished",
        "deleted",
    ]
    assert {name for _, name, _ in events} == {copy.name}
    assert all(seconds >= 0 for _, _, seconds in events)


async def test_a_second_lab_on_the_same_prefix_is_refused(
    cloud: FakeCloud, lab: Lab, tmp_path: Path
) -> None:
    with pytest.raises(AlreadyRunning):
        await new_lab(cloud, tmp_path).start()


async def test_impossible_requests_are_refused(lab: Lab) -> None:
    async with lab.copy("job", "build") as copy:
        with pytest.raises(ValueError, match="seconds"):
            await copy.run("true", 10_000)
        for name in ("/etc/passwd", "../x", ""):
            with pytest.raises(ValueError, match="path"):
                await copy.put({name: b""})


async def test_spares_are_let_go_after_a_quiet_spell_and_come_back_with_a_job(
    cloud: FakeCloud, tmp_path: Path
) -> None:
    lab = new_lab(cloud, tmp_path, spare_idle_seconds=0.05)
    await lab.start()
    await until(lambda: spares_ready(cloud, lab, 3))
    await asyncio.sleep(0.1)
    await lab.tidy()
    await until(lambda: not cloud.forks)
    await lab.tidy()
    assert not cloud.forks
    lab.wake()
    await until(lambda: spares_ready(cloud, lab, 3))
    await lab.close()


async def test_spares_stay_while_a_copy_is_in_use(cloud: FakeCloud, tmp_path: Path) -> None:
    lab = new_lab(cloud, tmp_path, spare_idle_seconds=0.05)
    await lab.start()
    async with lab.copy("job", "build"):
        await until(lambda: spares_ready(cloud, lab, 3))
        await asyncio.sleep(0.1)
        await lab.tidy()
        assert lab.spares_ready == 3
    await lab.close()


async def test_another_owners_sprites_are_left_alone(cloud: FakeCloud, tmp_path: Path) -> None:
    theirs = [f"{PREFIX}bbbbbbbb-copy-1", f"{PREFIX}bbbbbbbb-golden-1"]
    for name in [*theirs, f"{PREFIX}aaaaaaaa-copy-dead"]:
        cloud.sprites[name] = []
    lab = Lab(cloud, Limits(spare_copies=0), prefix=f"{PREFIX}aaaaaaaa-", lock_folder=tmp_path)
    await lab.start()
    await lab.close()
    assert set(cloud.sprites) == {*theirs, golden_name(f"{PREFIX}aaaaaaaa-")}
