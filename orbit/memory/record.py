"""One memory, and what a place to keep them must do."""

import secrets
from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol

from orbit.db import now
from orbit.models import Frozen


class Kind(StrEnum):
    WORK = "work"
    LESSONS = "lessons"
    TOOLS = "tools"
    LIKES = "likes"


class Record(Frozen):
    id: str
    text: str
    kind: Kind
    job_id: str
    time: str
    source: str
    # True if a passed check showed it, False if somebody only said it.
    proven: bool
    replaces: str | None = None
    replaced_by: str | None = None
    # What goes with the text and is not searched, such as a tool's program and cases.
    data: str = ""
    # The file it is about, if it came from a job on a file. Lessons never cross files.
    about: str = ""

    @classmethod
    def new(
        cls, *, text: str, kind: Kind, job_id: str, source: str, proven: bool, about: str = ""
    ) -> "Record":
        return cls(
            id=secrets.token_hex(12),
            text=text,
            kind=kind,
            job_id=job_id,
            time=now(),
            source=source,
            proven=proven,
            about=about,
        )


class MemoryDown(Exception):
    pass


class Backend(Protocol):
    """Records kept in named spaces. Every method raises MemoryDown if it cannot be reached."""

    kind: str

    async def upsert(self, space: str, record: Record) -> None: ...

    async def search(self, space: str, query: str, top: int) -> list[Record]: ...

    async def every(self, space: str) -> list[Record]: ...

    async def delete(self, space: str, ids: Sequence[str]) -> None: ...
