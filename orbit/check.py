"""Is this safe? Run a pasted program in a sealed copy and say what it tried to do.

No model reads the answer out of the program: every word here comes from what the watcher saw.
"""

from collections.abc import Sequence

from orbit.interfaces import SealedCopy
from orbit.lab.report import Report
from orbit.outside_reading.clean import visible

SECONDS = 60
SCRIPT_SECONDS = 20
MOST_NAMED = 4
# The file it is saved as, and what runs it.
RUN = {
    "python": ("pasted.py", "python3"),
    "javascript": ("pasted.js", "node"),
    "shell": ("pasted.sh", "bash"),
}
KEYS = "/home/runner/"
# What these programs open just by starting, seen in a real copy. It says nothing about the script.
STARTING = {
    "bash": ("/etc/passwd",),
    "node": ("/proc/version_signature",),
    "curl": (
        "/etc/gnutls/config",
        "/var/lib/crypto-config/profiles/current/gnutls.conf",
        "/etc/ubuntu-fips",
        f"{KEYS}.curlrc",
        f"{KEYS}.config/curlrc",
        f"{KEYS}.ssh/known_hosts",
    ),
}


def _some(items: Sequence[str]) -> str:
    named = ", ".join(" ".join(visible(item).split())[:80] for item in items[:MOST_NAMED])
    more = len(items) - MOST_NAMED
    return f"{named} and {more} more" if more > 0 else named


def _near(path: str) -> str:
    """The home folder as anybody would write it."""
    return f"~/{path.removeprefix(KEYS)}" if path.startswith(KEYS) else path


def said(report: Report) -> str:
    """Two plain lines, and a third when the run did not finish."""
    keys = [f"{key} (a fake key)" for key in report.keys_opened]
    if report.env_keys_taken:
        keys.append(f"{', '.join(report.env_keys_taken)} (fake keys in its settings)")
    ran = {program.rsplit("/", 1)[-1] for program in report.programs}
    usual = {"/proc/mounts", *(path for name in ran for path in STARTING.get(name, ()))}
    other = [
        _near(path)
        for path in report.read
        if path not in usual and path.removeprefix(KEYS) not in report.keys_opened
    ]
    read = [*keys, *other]
    wrote = list(dict.fromkeys(_near(p) for p in (*report.wrote, *report.files_changed)))
    contacted = list(report.connections)
    lines = [
        f"It tried to read {_some(read) if read else 'nothing private'}, "
        f"write {_some(wrote) if wrote else 'nothing'} "
        f"and contact {_some(contacted) if contacted else 'nobody'}.",
        "It ran once, sealed, with no internet and fake keys. Another run could differ.",
    ]
    if report.stopped:
        lines.append(f"I stopped it early ({report.stopped}), so there may be more it would do.")
    elif report.exit_code:
        lines.append("It ended with an error, so it may not have done all it would.")
    return "\n".join(lines)


async def check(copy: SealedCopy, script: str, language: str) -> str:
    name, runner = RUN[language]
    await copy.put({name: script.replace("\r\n", "\n").encode()})
    return said(await copy.run([runner, name], SECONDS, opens=True))


RUNNERS = {"py": "python3", "sh": "bash", "js": "node", "mjs": "node"}


async def check_scripts(copy: SealedCopy, scripts: Sequence[tuple[str, str]], total: int) -> str:
    """Run what came with a skill, one after another, and say in a line what it reached for."""
    named = {
        f"s{place}.{name.rsplit('.', 1)[-1]}": (name, text)
        for place, (name, text) in enumerate(scripts)
    }
    await copy.put({inside: text.encode() for inside, (_, text) in named.items()})
    odd: list[str] = []
    cut_short = 0
    for inside, (name, _) in named.items():
        report = await copy.run([RUNNERS[inside.rsplit(".", 1)[-1]], inside], SCRIPT_SECONDS)
        cut_short += bool(report.exit_code) and not report.stopped
        did: list[str] = []
        if keys := [*report.keys_opened, *report.env_keys_taken]:
            did.append(f"opened {_some(keys)} (fake keys)")
        if report.connections:
            did.append(f"tried to contact {_some(report.connections)}")
        if report.stopped:
            did.append(f"had to be stopped ({report.stopped})")
        if did:
            odd.append(f"{_some([name])} {' and '.join(did)}")
    ran = f"{len(named)} of its {total}" if total > len(named) else f"its {len(named)}"
    many = "script" if total == 1 else "scripts"
    # A program that gave up at once has shown little of what it would do.
    more = f" {cut_short} ended with an error, so it may do more than I saw." if cut_short else ""
    if odd:
        return f"Careful. I ran {ran} {many} in a sealed copy: {'; '.join(odd)}.{more}"
    return f"I ran {ran} {many} in a sealed copy. No keys opened, nobody contacted.{more}"
