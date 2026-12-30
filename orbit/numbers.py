"""Which of the numbers a program was given can be traced to something somebody wrote."""

import json
import re
from collections.abc import Sequence
from typing import cast

WRITTEN = re.compile(r"\d[\d,]*(?:\.\d+)?")
# A rule with one of these says what is used when the caller gives nothing.
DEFAULTED = re.compile(r"\b(default\w*|omitted|missing|not (provided|given|specified))\b", re.I)


def untraced(asked: str, *texts: str) -> list[str]:
    """Numbers in `asked` that none of the texts holds. Zero needs no source."""
    if not asked:
        return []
    return _unseen(_numbers(json.loads(asked)), texts)


def built_in(rules: Sequence[str], *texts: str) -> list[str]:
    """Numbers the program would use by itself that none of the texts holds."""
    used = [
        float(found.replace(",", ""))
        for rule in rules
        if DEFAULTED.search(rule)
        for found in WRITTEN.findall(rule)
    ]
    # Ones are counting words, as in "1 cent each".
    return _unseen([n for n in used if n != 1], texts)


def _unseen(numbers: list[float], texts: Sequence[str]) -> list[str]:
    seen = {float(found.replace(",", "")) for text in texts for found in WRITTEN.findall(text)}
    return [f"{n:g}" for n in dict.fromkeys(numbers) if n and n not in seen]


def _numbers(value: object) -> list[float]:
    if isinstance(value, dict):
        value = list(cast("dict[str, object]", value).values())
    if isinstance(value, list):
        return [n for part in cast("list[object]", value) for n in _numbers(part)]
    if isinstance(value, int | float) and not isinstance(value, bool):
        return [float(value)]
    return []
