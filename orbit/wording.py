"""What Orbit says at the end, in words a person can read. Plain code, no model.

The first text is what is shown: the answer, short. The second is kept behind "details".
"""

import json
import re

from orbit.helpers.results import Judged
from orbit.memory.secrets import looks_secret
from orbit.plain import answer

BUSY = "The free AI limit is busy or used up right now. Please try again later."
PAUSED = "Today's limit for AI use is reached."
OURS = "Something went wrong on our side."
# Text with any of these is about the machinery, not about the request.
INTERNAL = re.compile(
    r"(?:\b\w*(?:Error|Exception)\b:)|Traceback|/home/|/tmp/|/opt/|\b[A-Za-z]:\\|sprite\.internal|"
    r"lab2-orbit|orbit-live|api\.sprites|/v1/|gateway|connector|refused \(|\bFly\b|Pinecone said|"
    r"best programs are in"
)
# Field names, error names and raw values. None of these belong in the first thing read.
CODE = re.compile(r"\b\w+_\w+|\b\w+(?:Error|Exception)\b|\*\*|[{}]|\bdef ")
# Warnings the answer must never be read without.
CAVEATS = ("Not checked:", "I could not search the web")


def public_text(text: str) -> str:
    """Only the lines a stranger may read."""
    if "the AI is busy" in text:
        return BUSY
    if "today's limit" in text:
        return PAUSED
    kept = [ln for ln in text.splitlines() if not (INTERNAL.search(ln) or looks_secret(ln))]
    return "\n".join(kept).strip()


def _tests(passed: int, total: int) -> str:
    return f"{passed} of {total} {'test' if total == 1 else 'tests'}"


def answered(summary: str, judged: Judged | None) -> tuple[str, str]:
    """A finished job. A reply is shown as it is; a program's result comes without the working."""
    if judged is None or not judged.ranked:
        return summary, ""
    best = judged.ranked[0]
    got: dict[str, object] = json.loads(judged.answer) if judged.answer else {}
    if "value" in got:
        shown = [ln.strip() for ln in answer(got["value"]).splitlines() if ln.strip()]
    else:
        shown = ["Your program is ready. The Builder's message on the Board has it."]
    shown.append(f"Checked: it passed {_tests(best.passed, best.total)}.")
    lines = summary.splitlines()
    shown += [ln for ln in lines if ln.startswith(CAVEATS) or "http" in ln]
    # The chosen rules have a message of their own.
    rest = "\n".join(ln for ln in lines if not ln.startswith("I chose: "))
    return "\n".join(shown), rest


def failed(why: str, judged: Judged | None) -> tuple[str, str]:
    said = _why_not(why, judged)
    return said, "" if why.strip() == said else why


def _why_not(why: str, judged: Judged | None) -> str:
    if "the AI is busy" in why:
        return BUSY
    if "today's limit" in why:
        return PAUSED
    if judged and judged.ranked:
        best = judged.ranked[0]
        if best.passed < best.total:
            return (
                f"I could not get this right. The best try passed "
                f"{_tests(best.passed, best.total)}, so I am not giving an answer."
            )
        for line in why.splitlines():
            if line.startswith("I found no numbers"):
                return line
            if line.startswith("I could not work out your answer"):
                missing = line.rsplit("): ", 1)[-1]
                return f"I could not work out your answer: {missing}"
            if line.startswith("The program refused your numbers"):
                return "The program would not accept your numbers, so I have no answer."
            if line.startswith("I could not run the program"):
                return "I could not run the program on your numbers."
    cleaned = public_text(why)
    if not cleaned:
        return OURS
    return "It did not work." if CODE.search(cleaned) else cleaned
