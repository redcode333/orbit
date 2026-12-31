"""What the engine plugs into. Real helpers and the real coordinator implement these."""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from orbit.lab.report import Report
from orbit.models import (
    Decision,
    Finding,
    JobView,
    NewFinding,
    Outcome,
    Question,
    Task,
    TaskSpec,
)


class SealedCopy(Protocol):
    name: str

    async def put(self, files: Mapping[str, bytes]) -> None: ...

    async def run(
        self, command: str | Sequence[str], seconds: float, opens: bool = False
    ) -> Report: ...

    async def get(self, path: str) -> bytes: ...


class Lab(Protocol):
    def copy(
        self, job_id: str, purpose: str, on_event: Callable[[str, str, float], None] | None = None
    ) -> AbstractAsyncContextManager[SealedCopy]: ...

    def release(self, copy: object) -> None: ...

    def wake(self) -> None: ...


class Tools(Protocol):
    @property
    def cancelled(self) -> asyncio.Event: ...

    async def progress(self, text: str) -> None: ...

    async def post(self, finding: NewFinding) -> None: ...

    def copy(self, purpose: str) -> AbstractAsyncContextManager[SealedCopy]:
        """A sealed copy of this helper's own, deleted when the block ends."""
        ...


class Helper(Protocol):
    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome: ...


class Learner(Protocol):
    async def learn(self, job: JobView) -> None: ...


class Coordinator(Protocol):
    async def plan(self, job: JobView) -> Sequence[TaskSpec] | Question | Decision:
        """The first tasks, a question for the owner, or the answer if none are needed."""
        ...

    async def after_round(
        self, job: JobView, findings: Sequence[Finding]
    ) -> Sequence[TaskSpec] | Question | Decision:
        """Return the next round's tasks, or nothing when the job is ready to be decided.

        A question goes to the owner, and the same step is called again with the answer.
        """
        ...

    async def decide(self, job: JobView) -> Decision: ...
