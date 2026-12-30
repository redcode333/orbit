"""Where keys, the database and logs live: outside the project, so that no folder sync sees them."""

import os
import shutil
from pathlib import Path

# The database's own files travel with it.
MOVED = (".env", ".orbit-keys.json", "orbit.db", "orbit.db-wal", "orbit.db-shm")


def data_dir() -> Path:
    """%LOCALAPPDATA%\\Orbit on Windows. ORBIT_HOME overrides it."""
    if chosen := os.environ.get("ORBIT_HOME"):
        folder = Path(chosen)
    elif local := os.environ.get("LOCALAPPDATA"):
        folder = Path(local) / "Orbit"
    else:
        folder = Path.home() / ".local" / "share" / "orbit"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def move_data(project: Path, data: Path) -> list[str]:
    """Move what an earlier version left in the project. Nothing already moved is overwritten."""
    moved: list[str] = []
    database_there = (data / "orbit.db").exists()
    for name in MOVED:
        old, new = project / name, data / name
        if not old.is_file() or new.exists() or (name.startswith("orbit.db") and database_there):
            continue
        shutil.move(old, new)
        moved.append(name)
    return moved
