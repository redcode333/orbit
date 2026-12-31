"""Is this safe? Run a pasted program in a sealed copy and say what it tried to do.

No model reads the answer out of the program: every word here comes from what the watcher saw.
"""

from collections.abc import Sequence

from orbit.interfaces import SealedCopy
from orbit.lab.report import Report
from orbit.outside_reading.clean import visible

SECONDS = 60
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
