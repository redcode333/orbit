"""Places for running helpers, shared fairly between jobs."""

import asyncio
from collections import Counter, deque
from itertools import count


class FairSlots:
    """A free place goes to the waiting job that has the fewest helpers running."""

    def __init__(self, total: int, per_job: int) -> None:
        self._free = total
        self._per_job = per_job
        self._running: Counter[str] = Counter()
        self._waiting: dict[str, deque[asyncio.Future[None]]] = {}
        self._served: dict[str, int] = {}
        self._turn = count()

    def full(self, job_id: str) -> bool:
        """True if this job would have to wait for a place."""
        return not self._free or self._running[job_id] >= self._per_job

    async def acquire(self, job_id: str) -> None:
        place = asyncio.get_running_loop().create_future()
        self._waiting.setdefault(job_id, deque()).append(place)
        self._grant()
        try:
            await place
        except asyncio.CancelledError:
            if place.done() and not place.cancelled():
                self.release(job_id)
            raise

    def release(self, job_id: str) -> None:
        self._free += 1
        self._running[job_id] -= 1
        self._grant()

    def _grant(self) -> None:
        for job_id in list(self._waiting):
            queue = self._waiting[job_id]
            while queue and queue[0].done():
                queue.popleft()
            if not queue:
                del self._waiting[job_id]
        while self._free:
            ready = [job for job in self._waiting if self._running[job] < self._per_job]
            if not ready:
                return
            job_id = min(ready, key=lambda job: (self._running[job], self._served.get(job, -1)))
            queue = self._waiting[job_id]
            queue.popleft().set_result(None)
            if not queue:
                del self._waiting[job_id]
            self._free -= 1
            self._running[job_id] += 1
            self._served[job_id] = next(self._turn)
