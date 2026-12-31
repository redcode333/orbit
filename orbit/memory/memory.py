"""Long-term memory, kept apart for the owner and for each visitor.

SQLite is the live board. This holds only what is worth knowing next time.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable, Sequence

from orbit.memory.record import Backend, Kind, MemoryDown, Record
from orbit.memory.secrets import looks_secret
from orbit.models import Frozen

# Kinds worth reading before a job. "work" is a diary, not advice.
ADVICE = (Kind.LESSONS, Kind.TOOLS, Kind.LIKES)
FEW = 3


class Relation(Frozen):
    """How a new lesson stands to one old one."""

    id: str
    # "contradicts": both cannot be right. "related": better as one.
    how: str
    merged: str = ""


Judge = Callable[[str, Sequence[Record]], Awaitable[Relation | None]]


class SecretRefused(Exception):
    pass


class Recall(Frozen):
    records: tuple[Record, ...] = ()
    # True when memory could not be reached.
    off: bool = False


def _check(*texts: str) -> None:
    if any(looks_secret(text) for text in texts):
        # The text itself is left out of the error, so it cannot reach a log.
        raise SecretRefused("this looks like a key, password or token, so it was not saved")


class Memory:
    def __init__(self, backend: Backend, owner: str, space: str | None = None) -> None:
        self.backend = backend
        self.owner = owner
        self._space = space or f"o-{owner}"
        # The service takes a moment to show a write or a delete, so both are remembered here.
        self._fresh: dict[str, Record] = {}
        self._forgotten: set[str] = set()
        # One save at a time: each has to see the one before it to join with it.
        self._saving = asyncio.Lock()

    @property
    def kind(self) -> str:
        return self.backend.kind

    def visitor(self, name: str) -> "Memory":
        """A visitor's own memory. Nothing reachable from it leads to the owner's."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name):
            raise ValueError("a visitor's name is letters, digits, - and _")
        return Memory(self.backend, self.owner, f"v-{self.owner}-{name}")

    def _name(self, kind: Kind) -> str:
        return f"{self._space}-{kind}"

    async def save(self, record: Record, judge: Judge | None = None) -> bool:
        """False if memory is down.

        A related old lesson is joined into the new one. Where two disagree the proven one wins,
        and nothing unproven ever replaces something proven. Lessons about different files are
        left alone. Otherwise the newer keeps a link to what it replaced.
        """
        _check(record.text, record.source, record.data)
        async with self._saving:
            return await self._save(record, judge)

    async def _save(self, record: Record, judge: Judge | None) -> bool:
        try:
            if judge and record.kind == Kind.LESSONS:
                old = [r for r in await self._similar(record) if r.about == record.about]
                relation = await judge(record.text, old) if old else None
                match = next((r for r in old if relation and r.id == relation.id), None)
                if relation and match and match.proven and not record.proven:
                    # What was only said is kept beside what was proven, or not at all.
                    if relation.how == "contradicts":
                        return True
                elif relation and match:
                    update: dict[str, object] = {"replaces": match.id}
                    if relation.how == "related" and relation.merged:
                        _check(relation.merged)
                        update["text"] = relation.merged
                    await self.replace(match, record.model_copy(update=update))
                    return True
            await self._write(record)
        except MemoryDown:
            return False
        return True

    async def replace(self, old: Record, new: Record) -> None:
        _check(new.text, new.source, new.data)
        await self._write(old.model_copy(update={"replaced_by": new.id}))
        await self._write(new)

    async def recall(self, query: str, kinds: Sequence[Kind] = ADVICE) -> Recall:
        """The few memories of each kind that fit."""
        found: list[Record] = []
        try:
            for kind in kinds:
                hits = await self.backend.search(self._name(kind), query, FEW * 3)
                # A write too new to be searchable is offered first.
                new = [r for r in self._fresh.values() if r.kind == kind and r not in hits]
                current = self._current([*new, *hits])
                found += current[:FEW]
        except MemoryDown:
            return Recall(off=True)
        return Recall(records=tuple(found))

    async def every(self, kind: Kind) -> list[Record]:
        stored = {r.id: r for r in await self.backend.every(self._name(kind))}
        stored |= {r.id: r for r in self._fresh.values() if r.kind == kind}
        kept = [r for r in stored.values() if r.id not in self._forgotten]
        return sorted(kept, key=lambda r: r.time, reverse=True)

    async def correct(self, kind: Kind, record_id: str, text: str) -> Record:
        _check(text)
        old = next((r for r in await self.every(kind) if r.id == record_id), None)
        if old is None:
            raise KeyError(record_id)
        # The owner said it. No check has shown it.
        new = old.model_copy(update={"text": text, "source": "owner", "proven": False})
        await self._write(new)
        return new

    async def forget(self, kind: Kind, record_id: str) -> None:
        """Delete it for good. Raises MemoryDown if that could not be done."""
        await self.backend.delete(self._name(kind), [record_id])
        self._fresh.pop(record_id, None)
        self._forgotten.add(record_id)

    async def _write(self, record: Record) -> None:
        await self.backend.upsert(self._name(record.kind), record)
        self._fresh[record.id] = record

    async def _similar(self, record: Record) -> list[Record]:
        hits = await self.backend.search(self._name(record.kind), record.text, FEW)
        new = [r for r in self._fresh.values() if r.kind == record.kind and r not in hits]
        return self._current([*new, *hits])[:FEW]

    def _current(self, records: Sequence[Record]) -> list[Record]:
        """Drop what was forgotten or replaced, preferring what we know is newest."""
        found: dict[str, Record] = {}
        for record in records:
            latest = self._fresh.get(record.id, record)
            if latest.id not in self._forgotten and latest.replaced_by is None:
                found[latest.id] = latest
        return list(found.values())
