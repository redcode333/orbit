"""Two real jobs with a restart between them, to show that Orbit remembers.

uv run python -m scripts.brain_proof
"""

import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from orbit.app import PORT, owner_key
from orbit.client import ask
from orbit.models import Event
from orbit.paths import data_dir
from orbit.say import in_words

ROOT = Path(__file__).parent.parent
URL = f"http://127.0.0.1:{PORT}"
JOBS = {
    "A": "Split a dinner bill. Ravi is veg, so he doesn't pay for the chicken.",
    "B": "Work out what each friend owes for our meal. One of us eats no meat, "
    "so they must not be charged for the meat dishes.",
}


def start(log: Path) -> subprocess.Popen[bytes]:
    """The server writes to a file. A pipe nobody reads would fill and freeze it."""
    with log.open("wb") as out:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "orbit", "serve"],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    for _ in range(600):
        if "listening" in log.read_text(encoding="utf-8", errors="replace"):
            return process
        if process.poll() is not None:
            break
        time.sleep(0.5)
    print(log.read_text(encoding="utf-8", errors="replace"))
    raise SystemExit("orbit serve did not start")


def stop(process: subprocess.Popen[bytes], log: Path) -> None:
    process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGINT))
    process.wait(timeout=180)
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        print(f"  serve | {line}", flush=True)
    print(f"  serve | exited {process.returncode}", flush=True)


def rows(sql: str, *values: object) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(data_dir() / "orbit.db")) as db:
        db.row_factory = sqlite3.Row
        return db.execute(sql, values).fetchall()


async def settle(job_id: str) -> None:
    """Learning and copy clean-up finish after the job does. Wait until nothing new appears."""
    seen, quiet = -1, 0
    while quiet < 10:
        count = len(rows("select id from events where job_id=?", job_id))
        quiet = quiet + 1 if count == seen else 0
        seen = count
        await asyncio.sleep(2)


def report(name: str, job_id: str) -> None:
    events = [
        Event.model_validate({**dict(row), "data": json.loads(row["data"])})
        for row in rows("select * from events where job_id=? order by id", job_id)
    ]
    first = events[0].time
    print(f"\n===== Job {name}: {JOBS[name]}")
    for event in events:
        print(f"{(event.time - first).total_seconds():7.1f}s  {in_words(event)}")
    states = [e for e in events if e.kind == "job_state"]
    (job,) = rows("select state, summary, why from jobs where id=?", job_id)
    tasks = rows("select key, state, result, why from tasks where job_id=? order by seq", job_id)
    calls = rows("select * from model_calls where job_id=?", job_id)
    print(f"\njob {name}: {job['state']} in {(states[-1].time - first).total_seconds():.1f}s")
    print(f"outcome: {job['summary'] or job['why']}")
    for task in tasks:
        tries = json.loads(task["result"]).get("tries") if task["result"] else None
        print(f"task {task['key']}: {task['state']}" + (f", tries {tries}" if tries else ""))
        if task["key"] == "build" and task["result"]:
            print(json.loads(task["result"])["program"])
    used = {
        m: sum(c["input_tokens"] + c["output_tokens"] for c in calls if c["model"] == m)
        for m in {c["model"] for c in calls}
    }
    print(f"model calls: {len(calls)}, tokens: {sum(used.values())} {used}")
    print(f"finished at {datetime.now():%H:%M:%S}", flush=True)


async def run(name: str) -> None:
    log = Path(tempfile.gettempdir()) / f"orbit-proof-{name}.log"
    process = start(log)
    try:
        began = time.monotonic()

        def show(line: str) -> None:
            print(f"{time.monotonic() - began:7.1f}s  {line}", flush=True)

        async with asyncio.timeout(420):
            await ask(URL, owner_key(data_dir()), JOBS[name], show)
        job_id = rows("select id from jobs order by rowid desc limit 1")[0]["id"]
        await settle(job_id)
        report(name, job_id)
    finally:
        stop(process, log)


async def main() -> None:
    for name in sys.argv[1:] or ["A", "B"]:
        await run(name)


if __name__ == "__main__":
    asyncio.run(main())
