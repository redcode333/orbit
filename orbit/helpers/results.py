"""What one helper hands on: facts, a program that ran, or the outcome of an attack."""

from orbit.brain.provider import Source
from orbit.models import Frozen


class Facts(Frozen):
    facts: str
    sources: tuple[Source, ...]


class Built(Frozen):
    program: str
    output: str
    checks_exit: int
    copy_name: str
    tries: int


class Verdict(Frozen):
    held: bool
    exit_code: int
    output: str
    copy_name: str
