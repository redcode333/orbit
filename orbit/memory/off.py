"""Stands where memory would be when it cannot be reached, so that jobs still run."""

from collections.abc import Sequence
from typing import NoReturn

from orbit.memory.record import MemoryDown, Record


class Off:
    def __init__(self, why: str) -> None:
        self.kind = f"off: {why}"

    async def upsert(self, space: str, record: Record) -> None:
        self._fail()

    async def search(self, space: str, query: str, top: int) -> list[Record]:
        self._fail()

    async def every(self, space: str) -> list[Record]:
        self._fail()

    async def delete(self, space: str, ids: Sequence[str]) -> None:
        self._fail()

    def _fail(self) -> NoReturn:
        raise MemoryDown(self.kind)
