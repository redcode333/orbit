"""What every helper on one job agrees on: one function, numbered rules and exact examples."""

import hashlib
import json
from typing import Any, cast

from orbit.models import Frozen

# Money is compared to the cent.
CLOSE = 0.005


class Field(Frozen):
    name: str
    type: str
    meaning: str


class Case(Frozen):
    """One call of the function and what rule `rule` says must come of it."""

    id: str
    given: str
    # JSON text. Empty when `error` is true.
    expected: str
    # True if the function must raise ValueError.
    error: bool
    rule: int

    @classmethod
    def make(cls, *, given: object, expected: object, error: bool, rule: int) -> "Case":
        asked = json.dumps(given, sort_keys=True)
        wanted = "" if error else json.dumps(expected, sort_keys=True)
        digest = hashlib.sha256(f"{asked}|{wanted}|{error}".encode()).hexdigest()[:10]
        return cls(id=digest, given=asked, expected=wanted, error=error, rule=rule)

    def arguments(self) -> dict[str, Any]:
        return json.loads(self.given)

    def wanted(self) -> str:
        return "raise ValueError" if self.error else self.expected


class Contract(Frozen):
    function: str
    inputs: tuple[Field, ...]
    output: str
    rules: tuple[str, ...]
    examples: tuple[Case, ...]
    # Numbers of the rules Orbit chose itself, where the request did not say.
    chosen: tuple[int, ...] = ()
    # The request's own numbers, as the function's arguments in JSON. Empty if it gave none.
    asked: str = ""
    # For each number that had to be settled: its value, where it is from and why.
    sources: tuple[str, ...] = ()
    # Inputs that hold a fact to be looked up.
    looked_up: tuple[str, ...] = ()
    # The words settled for those that are text, so that none is written into a saved program.
    values: tuple[str, ...] = ()
    # True if the owner wants the program and no result from it.
    program_only: bool = False

    def numbers_missing(self) -> list[str]:
        """Numbers the function takes that the request's arguments lack."""
        if not self.asked:
            return []
        have = set(json.loads(self.asked))
        return [f.name for f in self.numbers() if f.name not in have]

    def unfilled(self) -> list[str]:
        """What an answer cannot be given without and the arguments lack."""
        have = set(json.loads(self.asked or "{}"))
        numbers = self.numbers_missing()
        return numbers + [n for n in self.looked_up if n not in have and n not in numbers]

    def numbers(self) -> list[Field]:
        kinds = ("number", "int", "float", "decimal")
        return [f for f in self.inputs if f.type.lower().startswith(kinds)]

    def signature(self) -> str:
        return f"{self.function}({', '.join(f.name for f in self.inputs)})"

    def text(self, *, examples: bool = True) -> str:
        inputs = "\n".join(f"- {f.name} ({f.type}): {f.meaning}" for f in self.inputs)
        rules = "\n".join(f"{n}. {rule}" for n, rule in enumerate(self.rules, 1))
        text = (
            f"main.py defines {self.signature()}, called with keyword arguments.\n"
            f"Inputs:\n{inputs}\nReturns (JSON values only): {self.output}\n"
            f"Rules:\n{rules}\nImpossible input raises ValueError."
        )
        if examples and self.examples:
            shown = "\n".join(
                f"- {self.function}(**{c.given}) -> {c.wanted()} (rule {c.rule})"
                for c in self.examples
            )
            text += f"\nExamples:\n{shown}"
        return text


def same(wanted: object, got: object) -> bool:
    """Equal as JSON, with numbers equal to the cent. True is not 1."""
    if isinstance(wanted, bool) or isinstance(got, bool):
        return wanted is got
    if isinstance(wanted, int | float) and isinstance(got, int | float):
        return abs(wanted - got) <= CLOSE
    if isinstance(wanted, dict) and isinstance(got, dict):
        first = cast("dict[str, object]", wanted)
        second = cast("dict[str, object]", got)
        return first.keys() == second.keys() and all(same(v, second[k]) for k, v in first.items())
    if isinstance(wanted, list) and isinstance(got, list):
        first_list = cast("list[object]", wanted)
        second_list = cast("list[object]", got)
        return len(first_list) == len(second_list) and all(
            same(a, b) for a, b in zip(first_list, second_list, strict=True)
        )
    return wanted == got
