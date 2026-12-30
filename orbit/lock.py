"""One owner at a time. The operating system frees the lock if the process dies."""

import os
import sys
from pathlib import Path


class AlreadyRunning(Exception):
    pass


class FileLock:
    def __init__(self, path: Path) -> None:
        self._file = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        self._held = False
        try:
            _lock(self._file)
        except OSError:
            os.close(self._file)
            raise AlreadyRunning(f"Orbit is already running: {path} is locked") from None
        self._held = True

    def release(self) -> None:
        if self._held:
            self._held = False
            os.close(self._file)


def _lock(file: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
