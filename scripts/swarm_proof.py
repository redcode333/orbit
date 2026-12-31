"""Run one proof job on a freshly started Orbit and report what happened.

uv run python -m scripts.swarm_proof A      # or B, D, E, F, M or P
Add --no-answer to leave Orbit's questions for the owner.
"""

import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import httpx

from orbit.app import PORT, owner_key
from orbit.client import ask
from orbit.models import Event
from orbit.paths import data_dir
from orbit.say import in_words

ROOT = Path(__file__).parent.parent
URL = f"http://127.0.0.1:{PORT}"
JOBS = {
    "A": "Split a dinner bill. Ravi is veg, so he doesn't pay for the chicken.",
    "B": "Four of us ate out. One eats no meat, one left before dessert, and there is a 10% "
    "tip. Who owes what?",
    "E": "Split a dinner bill between Ravi, Ana and Bo. Ravi eats no meat. The chicken curry was "
    "600, the lamb biryani 900, the naan 300 and there is no tip or tax.",
    "F": "What is the Bank of England base rate today, and how much interest does 2000 pounds "
    "earn in a year at that rate, without compounding?",
    "M": "marry me",
    "P": "Compare the latest iPhone with the latest Samsung Galaxy S. Which should I buy?",
    "D": "What is the standard VAT rate in the UK today, and what does a 40 pound bill come to "
    "with it added?",
}
ALWAYS_ALL = {"A": True, "B": False, "D": False, "E": False, "F": False, "M": False, "P": False}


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
    for _ in range(900):
        if "listening" in log.read_text(encoding="utf-8", errors="replace"):
            return process
        if process.poll() is not None:
            break
        time.sleep(0.5)
    print(log.read_text(encoding="utf-8", errors="replace"))
    raise SystemExit("orbit serve did not start")


def stop(process: subprocess.Popen[bytes], log: Path) -> None:
    process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGINT))
    process.wait(timeout=300)
    print(f"serve exited {process.returncode}. Its log:")
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        print(f"  | {line}")


def rows(sql: str, *values: object) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(data_dir() / "orbit.db")) as db:
        db.row_factory = sqlite3.Row
        return db.execute(sql, values).fetchall()


async def settle(job_id: str) -> None:
    """Learning and copy clean-up finish after the job does. Wait until nothing new appears."""
    seen, quiet = -1, 0
    while quiet < 15:
        count = len(rows("select id from events where job_id=?", job_id))
        quiet = quiet + 1 if count == seen else 0
        seen = count
        await asyncio.sleep(2)


def together(events: list[Event], helper: str) -> tuple[int, list[str]]:
    """The most of one kind that were running at one moment, each holding its own Sprite."""
    sprites: dict[str, str] = {}
    best: tuple[int, list[str]] = (0, [])
    open_now: dict[str, str] = {}
    for event in events:
        data = event.data
        if data.get("helper") != helper:
            continue
        task = str(data.get("task"))
        if event.kind == "copy_opened":
            sprites[task] = str(data["sprite"])
            open_now[task] = f"{data['name']} in {data['sprite']} at {event.time:%H:%M:%S.%f}"
            if len(open_now) > best[0]:
                best = (len(open_now), list(open_now.values()))
        elif event.kind == "copy_deleted" or data.get("state") in ("done", "failed", "stopped"):
            open_now.pop(task, None)
    return best


def report(name: str, job_id: str, out: Path) -> None:
    events = [
        Event.model_validate({**dict(row), "data": json.loads(row["data"])})
        for row in rows("select * from events where job_id=? order by id", job_id)
    ]
    first = events[0].time
    log = [f"{(e.time - first).total_seconds():7.1f}s  {in_words(e)}" for e in events]
    out.write_text("\n".join(log), encoding="utf-8")
    states = [e for e in events if e.kind == "job_state"]
    (job,) = rows("select state, summary, why from jobs where id=?", job_id)
    calls = rows("select * from model_calls where job_id=?", job_id)
    spent = rows("select coalesce(sum(usd),0) as usd from spend where job_id=?", job_id)[0]["usd"]
    print(f"\n===== Job {name}: {JOBS[name]}")
    print(f"job {job_id}: {job['state']} in {(states[-1].time - first).total_seconds():.1f}s")
    print(f"outcome: {job['summary'] or job['why']}")
    tries = [e.data["text"] for e in events if str(e.data.get("text", "")).startswith("try ")]
    print(f"builder tries: {len([t for t in tries if 'passed' in str(t)])}")
    print(f"fix rounds: {sum(e.kind == 'fixing' for e in events)}")
    used = {
        m: sum(c["input_tokens"] + c["output_tokens"] for c in calls if c["model"] == m)
        for m in {c["model"] for c in calls}
    }
    print(
        f"model calls: {len(calls)}, tokens: {sum(used.values())} {used}, list price ${spent:.4f}"
    )
    for helper in ("scout", "builder", "breaker", "judge"):
        most, who = together(events, helper)
        if most:
            print(f"most {helper}s at once: {most}: {'; '.join(who)}")
    print(f"log: {out}")
    print(f"finished at {datetime.now():%H:%M:%S}", flush=True)


async def reply() -> str | None:
    if "--no-answer" in sys.argv:
        return None
    print("  (answering for the owner: choose what is usual)", flush=True)
    return "Choose what is most usual, write it down as a rule and carry on."


async def run(name: str) -> None:
    logs = data_dir() / "logs"
    logs.mkdir(exist_ok=True)
    stamp = f"{name}-{datetime.now():%H%M%S}"
    process = start(logs / f"serve-{stamp}.log")
    try:
        headers = {"Authorization": f"Bearer {owner_key(data_dir())}"}
        async with httpx.AsyncClient(base_url=URL, headers=headers, timeout=60) as http:
            options = {"always_all": ALWAYS_ALL[name], "daily_usd": 2.0}
            (await http.put("/options", json=options)).raise_for_status()
        began = time.monotonic()

        def show(line: str) -> None:
            if "waiting for" not in line:
                print(f"{time.monotonic() - began:7.1f}s  {line}", flush=True)

        async with asyncio.timeout(1500):
            await ask(URL, owner_key(data_dir()), JOBS[name], show, reply)
        job_id = rows("select id from jobs order by rowid desc limit 1")[0]["id"]
        await settle(job_id)
        report(name, job_id, logs / f"events-{stamp}.txt")
    finally:
        stop(process, logs / f"serve-{stamp}.log")


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))
