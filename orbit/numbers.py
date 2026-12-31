"""Which of a program's numbers can be traced to somebody, and which are written into it."""

import ast
import json
import math
import re
from collections.abc import Sequence
from typing import cast

from orbit.contract import Case

WRITTEN = re.compile(r"\d[\d,]*(?:\.\d+)?")
# A rule with one of these says what is used when the caller gives nothing.
NUMBERED = re.compile(r"^\s*\d+\s*[.)]\s+")
DEFAULTED = re.compile(r"\b(default\w*|omitted|missing|not (provided|given|specified))\b", re.I)


# What percentages and rounding need. Anything else could be a rate or a price.
PLAIN = (0, 1, 100, 0.01)


def hard_coded(program: str) -> list[str]:
    """Numbers written into the code that the caller should pass in instead.

    Strict on purpose: a harmless constant costs a saved tool, a baked-in rate gives wrong answers.
    """
    try:
        tree = ast.parse(program)
    except (SyntaxError, ValueError):
        return ["a program that could not be read"]
    nodes = list(ast.walk(tree))
    # How many digits to round to is not a rate, whatever the number.
    digits = {
        id(part)
        for node in nodes
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "round"
        for argument in [*node.args[1:], *(k.value for k in node.keywords if k.arg == "ndigits")]
        for part in ast.walk(argument)
    }
    found = [
        number
        for node in nodes
        if isinstance(node, ast.Constant) and id(node) not in digits
        if (number := _written(node.value)) is not None and number not in PLAIN
    ]
    # A value used when the caller gives none has to be nothing, or one of a thing.
    found += [
        number
        for node in nodes
        if isinstance(node, ast.arguments)
        for default in [*node.defaults, *node.kw_defaults]
        if isinstance(default, ast.Constant)
        if (number := _written(default.value)) is not None and number not in (0, 1)
    ]
    return [f"{n:g}" for n in dict.fromkeys(found)]


def gamed(program: str, cases: Sequence[Case], rules: Sequence[str]) -> list[str]:
    """Numbers of the tests' own that a program holds, so that it can answer them by heart."""
    tested = [
        number
        for case in cases
        for text in (case.given, case.expected)
        if text
        for number in _numbers(json.loads(text))
    ]
    named = {n for rule in rules for n in written(NUMBERED.sub("", rule))}
    theirs = {n for n in tested if n not in named and n not in PLAIN}
    try:
        tree = ast.parse(program)
    except (SyntaxError, ValueError):
        return []
    # Answering by heart looks an input up: it compares, returns or tabulates the test's numbers.
    recited = [
        number
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare | ast.Return | ast.Dict)
        for part in ast.walk(node)
        if isinstance(part, ast.Constant)
        if (number := _written(part.value)) is not None and number in theirs
    ]
    digits = {
        number
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "round"
        for argument in node.args[1:]
        if isinstance(argument, ast.Constant)
        if (number := _written(argument.value)) is not None
    }
    return [f"{n:g}" for n in dict.fromkeys(recited) if n not in digits]


def quoted_in(program: str, values: Sequence[str]) -> list[str]:
    """Looked-up words that a program holds in its own text."""
    try:
        tree = ast.parse(program)
    except (SyntaxError, ValueError):
        return []
    texts = [
        node.value.lower()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    return [v for v in values if len(v) > 1 and any(v.lower() in text for text in texts)]


def _written(value: object) -> float | None:
    """A constant's number, one kept as text for exact decimals included."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def untraced(asked: str, *texts: str) -> list[str]:
    """Numbers in `asked` that none of the texts holds. Zero needs no source."""
    if not asked:
        return []
    return _unseen(_numbers(json.loads(asked)), texts)


def written(text: str) -> list[float]:
    """Every number written in the text."""
    return [float(found.replace(",", "")) for found in WRITTEN.findall(text)]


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
    seen = {number for text in texts for number in written(text)}
    return [f"{n:g}" for n in dict.fromkeys(numbers) if n and n not in seen]


def _numbers(value: object) -> list[float]:
    if isinstance(value, dict):
        value = list(cast("dict[str, object]", value).values())
    if isinstance(value, list):
        return [n for part in cast("list[object]", value) for n in _numbers(part)]
    if isinstance(value, int | float) and not isinstance(value, bool):
        return [float(value)]
    return []
