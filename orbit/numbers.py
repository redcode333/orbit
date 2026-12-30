"""Which of the numbers a program was given can be traced to something somebody wrote."""

import json
import re
from typing import cast

WRITTEN = re.compile(r"\d[\d,]*(?:\.\d+)?")


def untraced(asked: str, *texts: str) -> list[str]:
    """Numbers in `asked` that none of the texts holds. Zero needs no source."""
    if not asked:
        return []
    seen = {float(found.replace(",", "")) for text in texts for found in WRITTEN.findall(text)}
    return [f"{n:g}" for n in dict.fromkeys(_numbers(json.loads(asked))) if n and n not in seen]


def _numbers(value: object) -> list[float]:
    if isinstance(value, dict):
        value = list(cast("dict[str, object]", value).values())
    if isinstance(value, list):
        return [n for part in cast("list[object]", value) for n in _numbers(part)]
    if isinstance(value, int | float) and not isinstance(value, bool):
        return [float(value)]
    return []
