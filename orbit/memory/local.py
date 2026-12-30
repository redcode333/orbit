"""Memory in this process, matching words only. For tests and trials; it forgets on exit."""

import re
from collections.abc import Sequence

from orbit.memory.record import Record

SMALL = {"and", "are", "for", "from", "the", "that", "this", "with", "not"}


def words(text: str) -> set[str]:
    found = re.findall(r"[a-z0-9]+", text.lower())
    return {word.rstrip("s") for word in found if len(word) > 2 and word not in SMALL}


class LocalMemory:
    kind = "local word match, lost on exit (for tests)"

    def __init__(self) -> None:
        self.spaces: dict[str, dict[str, Record]] = {}

    async def upsert(self, space: str, record: Record) -> None:
        self.spaces.setdefault(space, {})[record.id] = record

    async def search(self, space: str, query: str, top: int) -> list[Record]:
        asked = words(query)
        scored = [
            (len(asked & words(record.text)), record)
            for record in self.spaces.get(space, {}).values()
        ]
        ranked = sorted(scored, key=lambda pair: -pair[0])
        return [record for score, record in ranked if score][:top]

    async def every(self, space: str) -> list[Record]:
        return list(self.spaces.get(space, {}).values())

    async def delete(self, space: str, ids: Sequence[str]) -> None:
        for record_id in ids:
            self.spaces.get(space, {}).pop(record_id, None)
