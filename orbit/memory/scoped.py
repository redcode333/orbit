"""One memory to hand around, which opens the owner's or a visitor's to suit the job."""

from collections.abc import Sequence

from orbit.memory.memory import ADVICE, Judge, Memory, Recall
from orbit.memory.record import Kind, Record
from orbit.visitor import VISITOR


class ScopedMemory(Memory):
    def __init__(self, owners: Memory) -> None:
        super().__init__(owners.backend, owners.owner)
        self._owners = owners
        # Kept, so that each visitor's own recent writes are remembered.
        self._visitors: dict[str, Memory] = {}

    def now(self) -> Memory:
        if not (name := VISITOR.get()):
            return self._owners
        if name not in self._visitors:
            self._visitors[name] = self._owners.visitor(name)
        return self._visitors[name]

    async def save(self, record: Record, judge: Judge | None = None) -> bool:
        return await self.now().save(record, judge)

    async def replace(self, old: Record, new: Record) -> None:
        await self.now().replace(old, new)

    async def recall(self, query: str, kinds: Sequence[Kind] = ADVICE) -> Recall:
        return await self.now().recall(query, kinds)

    async def every(self, kind: Kind) -> list[Record]:
        return await self.now().every(kind)

    async def correct(self, kind: Kind, record_id: str, text: str) -> Record:
        return await self.now().correct(kind, record_id, text)

    async def forget(self, kind: Kind, record_id: str) -> None:
        await self.now().forget(kind, record_id)
