"""What the lab needs from a cloud of small computers."""

from collections.abc import Sequence
from typing import Protocol

from orbit.models import Frozen

DENY_ALL = [{"domain": "*", "action": "deny"}]


class ExecResult(Frozen):
    exit_code: int
    stdout: str
    stderr: str


class Cloud(Protocol):
    async def list_names(self) -> list[str]: ...

    async def create(self, name: str) -> None: ...

    async def delete(self, name: str) -> None: ...

    async def checkpoints(self, name: str) -> list[str]: ...

    async def checkpoint(self, name: str, checkpoint_id: str) -> None: ...

    async def fork(self, source: str, checkpoint_id: str, name: str) -> None: ...

    async def seal(self, name: str) -> None:
        """Deny every outgoing connection."""
        ...

    async def policy(self, name: str) -> list[dict[str, str]]: ...

    async def run(self, name: str, argv: Sequence[str], seconds: float) -> ExecResult: ...

    async def write(self, name: str, path: str, data: bytes) -> None: ...

    async def keep_awake(self, name: str, seconds: int) -> None: ...

    async def close(self) -> None: ...
