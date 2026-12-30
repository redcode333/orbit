"""How many of each role, which model, how hard it thinks and how often it tries."""

from enum import StrEnum

from orbit.models import Frozen


class Who(StrEnum):
    ORBIT = "orbit"
    SCOUT = "scout"
    BUILDER = "builder"
    BREAKER = "breaker"


COUNTS = {Who.SCOUT: 1, Who.BUILDER: 1, Who.BREAKER: 1}
MOST_OF_A_KIND = 6
EFFORT = "medium"
TRIES = 3


class RoleSettings(Frozen):
    model: str
    # The model's own name for how hard to think, such as "low" or "high".
    effort: str
    tries: int = TRIES
    count: int = 1
