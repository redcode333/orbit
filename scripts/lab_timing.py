"""Time ten small runs with a spare copy ready and ten without.

uv run python -m scripts.lab_timing
"""

import asyncio
import statistics
import time
from pathlib import Path

from orbit.config import Limits
from orbit.identity import owner_id
from orbit.lab.connect import fly_lab
from orbit.lab.lab import Lab
from orbit.paths import data_dir

ROOT = Path(__file__).parent.parent
RUNS = 10


async def one(lab: Lab) -> float:
    started = time.monotonic()
    async with lab.copy("timing", "measure") as copy:
        report = await copy.run("python3 -c 'print(1)'", 30)
    assert report.stdout == "1\n", report
    return time.monotonic() - started


async def measure(spares: int) -> list[float]:
    lab = fly_lab(
        data_dir() / ".env", Limits(spare_copies=spares), owner_id(data_dir() / "orbit.db")
    )
    await lab.start()
    times: list[float] = []
    try:
        for _ in range(RUNS):
            # Each run with spares starts with all of them ready, as after a quiet moment.
            while lab.spares_ready < spares:  # noqa: ASYNC110
                await asyncio.sleep(0.5)
            times.append(await one(lab))
    finally:
        await lab.close()
    return times


async def main() -> None:
    for label, spares in (("with a spare", 3), ("without a spare", 0)):
        times = await measure(spares)
        each = ", ".join(f"{t:.1f}" for t in times)
        print(f"{label:<16} median {statistics.median(times):5.2f}s  slowest {max(times):5.2f}s")
        print(f"{'':<16} all: {each}")


if __name__ == "__main__":
    asyncio.run(main())
