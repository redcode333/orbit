import asyncio

from orbit.slots import FairSlots


async def take(slots: FairSlots, job: str, order: list[str]) -> None:
    await slots.acquire(job)
    order.append(job)


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_a_small_job_is_served_before_the_rest_of_a_big_one() -> None:
    slots, order = FairSlots(total=2, per_job=2), list[str]()
    waiting = [asyncio.create_task(take(slots, "big", order)) for _ in range(6)]
    await settle()
    waiting.append(asyncio.create_task(take(slots, "small", order)))
    await settle()
    slots.release("big")
    await settle()
    assert order == ["big", "big", "small"]
    for task in waiting:
        task.cancel()


async def test_one_job_cannot_pass_its_own_cap() -> None:
    slots, order = FairSlots(total=5, per_job=2), list[str]()
    waiting = [asyncio.create_task(take(slots, "big", order)) for _ in range(4)]
    await settle()
    assert len(order) == 2
    for task in waiting:
        task.cancel()


async def test_a_cancelled_wait_does_not_lose_a_slot() -> None:
    slots, order = FairSlots(total=1, per_job=1), list[str]()
    await slots.acquire("a")
    gone = asyncio.create_task(take(slots, "b", order))
    await settle()
    # Freed and granted to b, which is cancelled before it can run.
    slots.release("a")
    gone.cancel()
    await settle()
    async with asyncio.timeout(1):
        await slots.acquire("c")
