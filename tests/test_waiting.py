"""When Fly has no room, a copy waits for it and says so."""

import asyncio
from contextlib import suppress
from pathlib import Path

from orbit.config import Limits
from orbit.lab.fly import FlyError
from orbit.lab.lab import Lab

from .fake_cloud import FakeCloud
from .scripted import until


async def test_fly_refusing_for_now_is_waited_out(tmp_path: Path) -> None:
    cloud = FakeCloud()
    lab = Lab(cloud, Limits(spare_copies=0), lock_folder=tmp_path, busy_wait=0.01)
    await lab.start()
    fork, refusals = cloud.fork, [3]

    async def full(source: str, checkpoint_id: str, name: str) -> None:
        if refusals[0]:
            refusals[0] -= 1
            raise FlyError("too many running", "limit", 429)
        await fork(source, checkpoint_id, name)

    cloud.fork = full
    seen: list[str] = []
    async with lab.copy("j", "work", lambda kind, name, seconds: seen.append(kind)):
        pass
    assert seen[:2] == ["waiting", "opened"] and refusals == [0]
    await lab.close()


async def test_our_own_limit_is_waited_out_too(tmp_path: Path) -> None:
    limits = Limits(spare_copies=0, copies_overall=1)
    lab = Lab(FakeCloud(), limits, lock_folder=tmp_path)
    await lab.start()
    seen: list[str] = []
    release = asyncio.Event()

    async def hold() -> None:
        async with lab.copy("a", "work"):
            await release.wait()

    async def second() -> None:
        async with lab.copy("b", "work", lambda kind, name, seconds: seen.append(kind)):
            pass

    first = asyncio.create_task(hold())
    await until(lambda: len(lab.cloud.forked) == 1)  # pyright: ignore
    then = asyncio.create_task(second())
    await until(lambda: "waiting" in seen)
    release.set()
    with suppress(TimeoutError):
        await asyncio.wait_for(asyncio.gather(first, then), 2)
    assert "opened" in seen
    await lab.close()
