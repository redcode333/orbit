"""What one helper hands on: facts, a program, cases to try, or a ranking."""

from orbit.contract import Case
from orbit.models import Frozen
from orbit.search import Page


class Facts(Frozen):
    facts: str
    links: str
    pages: tuple[Page, ...] = ()


class Built(Frozen):
    name: str
    program: str
    passed: int
    total: int
    tries: int
    # What the last try changed, in the builder's words. Never shown to the Breaker.
    changed: str = ""


class Cases(Frozen):
    cases: tuple[Case, ...]


class Fault(Frozen):
    case: Case
    got: str


class Scored(Frozen):
    name: str
    program: str
    passed: int
    total: int
    seconds: float
    faults: tuple[Fault, ...] = ()

    def rank(self) -> tuple[int, float, int]:
        """Passed everything first, then faster to the nearest tenth, then shorter."""
        return (self.total - self.passed, round(self.seconds, 1), len(self.program))


class Judged(Frozen):
    ranked: tuple[Scored, ...]
    # Every case that counts. Each has been checked against its rule if anything failed it.
    cases: tuple[Case, ...]
    checked: tuple[str, ...]
    dropped: int
    # What the best program gave for the request's own numbers, as JSON.
    answer: str = ""
