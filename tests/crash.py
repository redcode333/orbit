"""Start a script in a new Python process, then kill it as a crash would."""

import contextlib
import os
import signal
import subprocess
import sys
import textwrap
from collections.abc import Generator
from pathlib import Path

ROOT = Path(__file__).parent.parent

# On Windows a virtual environment's python.exe only launches the real one, so killing the
# process that was started would leave the script running. The script reports its own id.
PREFIX = "import os; print(os.getpid(), flush=True)\n"


@contextlib.contextmanager
def crashing(script: str, *args: str) -> Generator[list[str]]:
    """Yield the words of the script's first line of output, then kill it on exit."""
    process = subprocess.Popen(
        [sys.executable, "-c", PREFIX + textwrap.dedent(script), *args],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout
    pid = int(process.stdout.readline())
    try:
        yield process.stdout.readline().split()
    finally:
        os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        process.wait()
        process.stdout.close()
