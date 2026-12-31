"""Nothing is written outside Orbit until the owner says Yes to exactly that write.

The owner is shown `shown()`. Yes names the mark of what was shown, so a write that changed
afterwards is not the one that was agreed to.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable

from orbit.memory.secrets import looks_secret
from orbit.models import Frozen


class Refused(Exception):
    pass


class Write(Frozen):
    """One thing to be written: where, under what name, and the whole of it."""

    where: str
    name: str
    content: str

    def mark(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump()).encode()).hexdigest()[:16]

    def shown(self) -> str:
        return f"Write {self.name} to {self.where}:\n\n{self.content}"


Writer = Callable[[Write], Awaitable[None]]


class Gate:
    """Holds each job's write until it is agreed to or dropped. A write happens at most once."""

    def __init__(self, writer: Writer) -> None:
        self._writer = writer
        self._waiting: dict[str, Write] = {}

    def propose(self, job_id: str, write: Write) -> str:
        if looks_secret(write.content) or looks_secret(write.name):
            raise Refused("this looks like it holds a key, so it will not be written")
        self._waiting[job_id] = write
        return write.mark()

    def waiting(self, job_id: str) -> Write | None:
        return self._waiting.get(job_id)

    def drop(self, job_id: str) -> None:
        self._waiting.pop(job_id, None)

    async def yes(self, job_id: str, mark: str) -> None:
        write = self._waiting.get(job_id)
        if write is None or write.mark() != mark:
            raise Refused("that is not the write that is waiting")
        del self._waiting[job_id]
        await self._writer(write)
