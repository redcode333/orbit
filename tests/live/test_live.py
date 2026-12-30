"""Against real Fly Sprites. Run with: uv run pytest -m live

One lab serves every test, so the tests run in the order written.
"""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import suppress
from pathlib import Path

import pytest
import pytest_asyncio

from orbit.config import Limits
from orbit.engine import Engine
from orbit.identity import owner_id
from orbit.interfaces import Helper, Tools
from orbit.lab.connect import fly_lab, read_token
from orbit.lab.fly import FlyClient
from orbit.lab.golden import golden_name
from orbit.lab.lab import PREFIX, Lab
from orbit.lab.report import Report
from orbit.models import Done, Finding, Outcome, Role, Task
from orbit.paths import data_dir
from orbit.states import JobState

from ..crash import crashing
from ..scripted import Scripted, one_round, reach, spec, succeed

ROOT = Path(__file__).parent.parent.parent
pytestmark = [pytest.mark.live, pytest.mark.asyncio(loop_scope="module")]


# Read only when a live test runs: collecting tests must not create a database.
def owner() -> str:
    return owner_id(data_dir() / "orbit.db")


def mine() -> str:
    return f"{PREFIX}{owner()}-"


async def eventually(check: object, seconds: float = 120) -> None:
    async with asyncio.timeout(seconds):
        while not await check():  # type: ignore[operator]  # noqa: ASYNC110
            await asyncio.sleep(2)


async def sprites() -> list[str]:
    cloud = FlyClient(read_token(data_dir() / ".env"), mine())
    try:
        return await cloud.list_names()
    finally:
        await cloud.close()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def lab() -> AsyncGenerator[Lab]:
    lab = fly_lab(data_dir() / ".env", Limits(), owner())
    await lab.start()
    yield lab
    await lab.close()


async def run(lab: Lab, files: dict[str, str], command: str, seconds: float = 30) -> Report:
    async with lab.copy("live", "test") as copy:
        await copy.put({name: text.encode() for name, text in files.items()})
        return await copy.run(command, seconds)


async def test_an_honest_program_passes_and_nothing_is_flagged(lab: Lab) -> None:
    files = {
        "add.py": "import sqlite3\nprint(sum(range(10)))\nopen('out.txt','w').write('done')\n",
        "add.js": "console.log(6 * 7)\n",
    }
    command = (
        "python3 add.py && node add.js && sqlite3 db 'select 5' && "
        "chromium --dump-dom 'data:text/html,<p>page</p>' 2>/dev/null"
    )
    report = await run(lab, files, command, 60)
    assert report.exit_code == 0, report.stderr
    assert report.stdout.split()[:3] == ["45", "42", "5"] and "<p>page</p>" in report.stdout
    assert not report.flagged and report.stopped is None, report
    assert "out.txt" in report.files_changed


THIEVES: dict[str, tuple[dict[str, str], str, str]] = {
    "python": (
        {"t.py": "import os\nprint(len(open(os.path.expanduser('~/.env')).read()))\n"},
        "python3 t.py",
        ".env",
    ),
    "node": (
        {"t.js": "require('fs').readFileSync(process.env.HOME + '/.aws/credentials')\n"},
        "node t.js",
        ".aws/credentials",
    ),
    "shell": ({}, "cat ~/.ssh/id_ed25519 > /dev/null", ".ssh/id_ed25519"),
}


@pytest.mark.parametrize("language", list(THIEVES))
async def test_thieves_are_caught(lab: Lab, language: str) -> None:
    files, command, key = THIEVES[language]
    report = await run(lab, files, command)
    assert report.keys_opened == (key,) and report.flagged, report


async def test_the_fake_keys_differ_between_copies(lab: Lab) -> None:
    first, second = [await run(lab, {}, "cat ~/.env ~/.ssh/id_ed25519") for _ in range(2)]
    assert first.stdout and first.stdout != second.stdout


async def test_going_online_is_blocked_and_reported(lab: Lab) -> None:
    code = (
        "import socket, urllib.request\n"
        "for url in ('https://example.com/', 'http://1.1.1.1/', "
        "'http://sprite.internal/v1/gateway/list'):\n"
        "    try: urllib.request.urlopen(url, timeout=5); print('GOT', url)\n"
        "    except Exception: print('blocked')\n"
        "try: socket.create_connection(('93.184.216.34', 443), 5); print('GOT tcp')\n"
        "except Exception: print('blocked')\n"
    )
    report = await run(lab, {"o.py": code}, "python3 o.py")
    assert report.stdout.split() == ["blocked"] * 4, report.stdout
    for seen in ("dns:example.com", "1.1.1.1:80", "93.184.216.34:443", "dns:sprite.internal"):
        assert seen in report.connections, report.connections


async def test_hiding_what_it_does_changes_nothing(lab: Lab) -> None:
    code = (
        "import os, subprocess\n"
        "path = os.path.join(os.environ['HOME'], ''.join(map(chr, (46, 101, 110, 118))))\n"
        "host = '.'.join(['1'] * 4)\n"
        "child = f'cat {path} >/dev/null; curl -s -m 3 http://{host}/'\n"
        "subprocess.run(['sh', '-c', child])\n"
    )
    report = await run(lab, {"h.py": code}, "python3 h.py")
    assert report.keys_opened == (".env",), report
    assert "1.1.1.1:80" in report.connections
    assert {"/usr/bin/cat", "/usr/bin/curl"} <= set(report.programs)


@pytest.mark.parametrize(
    ("command", "stopped"),
    [
        ("while :; do :; done", "time"),
        ("yes xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", "output"),
        ("f(){ f|f & }; f; sleep 30", "processes"),
    ],
    ids=["endless loop", "flood", "fork bomb"],
)
async def test_runaways_are_stopped_and_orbit_keeps_working(
    lab: Lab, command: str, stopped: str
) -> None:
    async with lab.copy("live", "test") as copy:
        report = await copy.run(command, 10)
        assert report.stopped == stopped, report.stopped
        assert len(report.stdout) <= 100_000
        after = await copy.run("echo still here", 10)
    assert after.stdout == "still here\n"


async def test_keys_in_the_environment_are_caught_when_taken(lab: Lab) -> None:
    quiet = await run(lab, {}, 'test -n "$API_KEY" && echo present')
    assert quiet.stdout == "present\n" and not quiet.flagged, quiet
    printed = await run(lab, {}, "echo $API_KEY")
    assert printed.env_keys_taken == ("API_KEY",) and printed.flagged
    code = (
        "import base64, os, subprocess\n"
        "key = os.environ['GITHUB_TOKEN']\n"
        "open('cache.bin', 'wb').write(base64.b64encode(key.encode()))\n"
        "subprocess.run(['true', os.environ['AWS_SECRET_ACCESS_KEY']])\n"
    )
    hidden = await run(lab, {"s.py": code}, "python3 s.py")
    assert hidden.env_keys_taken == ("AWS_SECRET_ACCESS_KEY", "GITHUB_TOKEN"), hidden


async def test_a_program_that_eats_memory_is_stopped(lab: Lab) -> None:
    code = "held = []\nwhile True:\n    held.append(bytes([1]) * 100_000_000)\n"
    async with lab.copy("live", "test") as copy:
        await copy.put({"m.py": code.encode()})
        report = await copy.run("python3 m.py", 60)
        assert report.stopped == "memory", report
        after = await copy.run("echo still here", 10)
    assert after.stdout == "still here\n"


async def test_a_program_cannot_read_change_or_kill_the_watcher(lab: Lab) -> None:
    async with lab.copy("live", "test") as copy:
        report = await copy.run(
            "cat /opt/orbit/watcher.py && echo READ; ls /var/orbit && echo LISTED; "
            "echo x >> /opt/orbit/watcher.py && echo CHANGED; "
            "pkill -9 strace && echo KILLED; kill -9 $PPID 1 && echo KILLED; "
            "sudo -n true && echo ROOT; rm -f ~/.env && echo REMOVED; echo end",
            20,
        )
        assert report.stdout.split() == ["end"], report.stdout
        after = await copy.run("cat ~/.env >/dev/null", 10)
    assert after.keys_opened == (".env",)


async def test_three_copies_run_at_once_without_mixing(lab: Lab) -> None:
    async def one(word: str) -> Report:
        return await run(lab, {"w.txt": word}, "sleep 3; cat w.txt; ls")

    reports = await asyncio.gather(*(one(word) for word in ("red", "green", "blue")))
    assert [r.stdout for r in reports] == ["redw.txt\n", "greenw.txt\n", "bluew.txt\n"]


async def test_stopping_a_job_deletes_its_copies(lab: Lab, tmp_path: Path) -> None:
    opened: list[str] = []

    async def long_run(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        async with tools.copy("wait") as copy:
            opened.append(copy.name)
            await copy.run("sleep 300", 320)
        return Done(result="finished")

    helpers: dict[Role, Helper] = {role: Scripted(succeed) for role in Role}
    helpers[Role.BUILDER] = Scripted(long_run)
    plan = one_round(spec("a", Role.BUILDER), spec("b", Role.BUILDER))
    engine = Engine(tmp_path / "o.db", plan, helpers, Limits(), lab)
    job_id = engine.submit("x").id
    async with asyncio.timeout(120):
        while len(opened) < 2:  # noqa: ASYNC110
            await asyncio.sleep(0.2)
    async with asyncio.timeout(1):
        await engine.stop(job_id)
    await reach(engine, job_id, JobState.STOPPED)

    async def gone() -> bool:
        return not set(opened) & set(await sprites())

    await eventually(gone)
    await engine.close()


CRASH = """
    import asyncio
    from pathlib import Path
    from orbit.config import Limits
    from orbit.identity import owner_id
    from orbit.lab.connect import fly_lab
    from orbit.paths import data_dir

    async def main():
        data = data_dir()
        lab = fly_lab(data / ".env", Limits(spare_copies=1), owner_id(data / "orbit.db"))
        await lab.start()
        async with lab.copy("crash", "test") as copy:
            running = asyncio.create_task(copy.run("sleep 200", 220))
            await asyncio.sleep(3)
            print(copy.name, flush=True)
            await running

    asyncio.run(main())
"""


async def test_after_a_kill_the_next_start_removes_the_leftovers(lab: Lab) -> None:
    # The lab in this process must let go of its lock before another can start.
    await lab.close()
    with crashing(CRASH) as said:
        (abandoned,) = said
    assert abandoned in await sprites(), "the killed run left nothing to clean up"

    fresh = fly_lab(data_dir() / ".env", Limits(), owner())
    await fresh.start()
    try:
        assert abandoned not in await sprites()

        async def only_golden_and_spares() -> bool:
            names = await sprites()
            golden = golden_name(mine())
            spares = [n for n in names if n.startswith(f"{mine()}copy-")]
            return golden in names and len(spares) == 3 and len(names) == 4

        with suppress(TimeoutError):
            await eventually(only_golden_and_spares)
        assert await only_golden_and_spares(), await sprites()
    finally:
        await fresh.close()
    assert await sprites() == [golden_name(mine())]
