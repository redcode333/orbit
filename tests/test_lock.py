from pathlib import Path

import pytest

from orbit.lock import AlreadyRunning, FileLock

from .crash import crashing
from .scripted import make_engine, one_round


def test_a_lock_is_held_until_released(tmp_path: Path) -> None:
    first = FileLock(tmp_path / "x.lock")
    with pytest.raises(AlreadyRunning):
        FileLock(tmp_path / "x.lock")
    first.release()
    first.release()
    FileLock(tmp_path / "x.lock").release()


async def test_a_second_engine_on_one_database_is_refused(tmp_path: Path) -> None:
    first = make_engine(tmp_path / "o.db", one_round())
    with pytest.raises(AlreadyRunning, match="already running"):
        make_engine(tmp_path / "o.db", one_round())
    await first.close()
    await make_engine(tmp_path / "o.db", one_round()).close()


HOLD = """
    import sys, time
    from pathlib import Path
    from orbit.lock import FileLock
    lock = FileLock(Path(sys.argv[1]))
    print("held", flush=True)
    time.sleep(60)
"""


def test_the_lock_holds_across_processes_and_is_freed_by_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "x.lock"
    with crashing(HOLD, str(path)) as said:
        assert said == ["held"]
        with pytest.raises(AlreadyRunning):
            FileLock(path)
    FileLock(path).release()
