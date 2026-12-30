"""What the engine plugs into. Real helpers and the real coordinator implement these."""

import asyncio
from collections.abc import Sequence
from typing import Protocol

from orbit.models import Decision, Finding, JobView, NewFinding, Outcome, Task, TaskSpec


class Tools(Protocol):
    @property
    def cancelled(self) -> asyncio.Event: ...

    async def progress(self, text: str) -> None: ...

    async def post(self, finding: NewFinding) -> None: ...


class Helper(Protocol):
    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome: ...


class Coordinator(Protocol):
    async def plan(self, job: JobView) -> Sequence[TaskSpec]: ...

    async def after_round(self, job: JobView, findings: Sequence[Finding]) -> Sequence[TaskSpec]:
        """Return the next round's tasks, or nothing when the job is ready to be decided."""
        ...

    async def decide(self, job: JobView) -> Decision: ...
