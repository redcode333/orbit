"""A lab that really runs the files, in a temporary folder on this machine. For tests only."""

import asyncio
import secrets
import sys
import tempfile
import time
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from orbit.lab.report import Report


class LocalCopy:
    def __init__(self, folder: Path) -> None:
        self.name = f"copy-{secrets.token_hex(3)}"
        self.folder = folder

    async def put(self, files: Mapping[str, bytes]) -> None:
        for name, data in files.items():
            (self.folder / name).write_bytes(data)

    async def run(
        self, command: str | Sequence[str], seconds: float, opens: bool = False
    ) -> Report:
        assert not isinstance(command, str)
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *command[1:],
            cwd=self.folder,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(process.communicate(), seconds)
        return Report(
            exit_code=process.returncode or 0,
            stdout=out.decode(),
            stderr=err.decode(),
            truncated=False,
            seconds=time.monotonic() - started,
            stopped=None,
            keys_opened=(),
            env_keys_taken=(),
            connections=(),
            programs=(),
            files_changed=(),
        )

    async def get(self, path: str) -> bytes:
        return (self.folder / path).read_bytes()


class LocalLab:
    def __init__(self) -> None:
        self.opened: list[str] = []
        self.open: set[str] = set()
        self.most_open = 0

    @asynccontextmanager
    async def copy(
        self, job_id: str, purpose: str, on_event: Callable[[str, str, float], None] | None = None
    ) -> AsyncGenerator[LocalCopy]:
        with tempfile.TemporaryDirectory() as folder:
            copy = LocalCopy(Path(folder))
            self.opened.append(copy.name)
            self.open.add(copy.name)
            self.most_open = max(self.most_open, len(self.open))
            if on_event:
                on_event("opened", copy.name, 0)
            try:
                yield copy
            finally:
                self.open.discard(copy.name)
                if on_event:
                    on_event("deleted", copy.name, 0)

    def release(self, copy: object) -> None:
        pass

    def wake(self) -> None:
        pass
