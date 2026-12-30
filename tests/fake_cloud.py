"""An in-memory stand-in for Sprites, with the watcher's answers scripted."""

import asyncio
import base64
import json
from collections.abc import Sequence
from typing import Any

from orbit.lab.cloud import DENY_ALL, ExecResult
from orbit.lab.fly import FlyError
from orbit.lab.lab import CHECKS, MARK

REPORT: dict[str, Any] = {
    "exit_code": 0,
    "stdout": "ok\n",
    "stderr": "",
    "truncated": False,
    "seconds": 0.1,
    "stopped": None,
    "keys_opened": [],
    "env_keys_taken": [],
    "connections": [],
    "programs": ["/usr/bin/true"],
    "files_changed": [],
}


class FakeCloud:
    def __init__(self) -> None:
        self.sprites: dict[str, list[dict[str, str]]] = {}
        self.saved: dict[str, list[str]] = {}
        self.forked: list[str] = []
        self.deleted: list[str] = []
        self.operations: list[tuple[str, str]] = []
        self.awake: list[str] = []
        self.results = dict.fromkeys(CHECKS, "closed")
        self.fork_policy: list[dict[str, str]] | None = None
        self.hold_run = asyncio.Event()
        self.hold_run.set()
        self.failing_deletes = 0
        # Reports to give, in order, before the ordinary one.
        self.reports: list[dict[str, Any]] = []
        self.most_forks = 0

    @property
    def forks(self) -> list[str]:
        return [name for name in self.sprites if "-copy-" in name]

    async def list_names(self) -> list[str]:
        return [name for name in self.sprites if name.startswith("lab2-orbit-")]

    async def create(self, name: str) -> None:
        self.sprites[name] = []

    async def delete(self, name: str) -> None:
        await asyncio.sleep(0)
        if self.failing_deletes:
            self.failing_deletes -= 1
            raise FlyError("could not delete")
        if self.sprites.pop(name, None) is not None:
            self.deleted.append(name)

    async def checkpoints(self, name: str) -> list[str]:
        return self.saved.get(name, [])

    async def checkpoint(self, name: str, checkpoint_id: str) -> None:
        self.saved[name] = [checkpoint_id]

    async def fork(self, source: str, checkpoint_id: str, name: str) -> None:
        await asyncio.sleep(0.001)
        assert checkpoint_id in self.saved[source]
        assert name not in self.forked, "a copy's name was used twice"
        self.forked.append(name)
        inherited = self.sprites[source]
        self.sprites[name] = inherited if self.fork_policy is None else self.fork_policy
        self.most_forks = max(self.most_forks, len(self.forks))

    async def seal(self, name: str) -> None:
        self.sprites[name] = DENY_ALL

    async def policy(self, name: str) -> list[dict[str, str]]:
        return self.sprites[name]

    async def run(self, name: str, argv: Sequence[str], seconds: float) -> ExecResult:
        if name not in self.sprites:
            raise FlyError("sprite not found", "not_found", 404)
        if "bash" in argv:
            self.operations.append((name, "recipe"))
            return ExecResult(exit_code=0, stdout="", stderr="")
        operation, payload = argv[-2], json.loads(base64.b64decode(argv[-1]))
        self.operations.append((name, operation))
        answer: dict[str, Any] = {}
        if operation == "prove":
            answer = {"results": self.results}
        elif operation == "run":
            await self.hold_run.wait()
            answer = REPORT | {"stdout": " ".join(payload["command"])}
            if self.reports:
                answer |= self.reports.pop(0)
        elif operation == "get":
            answer = {"data": base64.b64encode(b"contents").decode()}
        return ExecResult(exit_code=0, stdout=f"noise\n{MARK}{json.dumps(answer)}\n", stderr="")

    async def write(self, name: str, path: str, data: bytes) -> None:
        self.operations.append((name, f"write {path.split('/')[1]}"))

    async def keep_awake(self, name: str, seconds: int) -> None:
        self.awake.append(name)

    async def close(self) -> None:
        pass
