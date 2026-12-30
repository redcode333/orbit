"""Which model each role uses, and how hard it tries."""

from enum import StrEnum

from orbit.models import Frozen


class Who(StrEnum):
    ORBIT = "orbit"
    SCOUT = "scout"
    BUILDER = "builder"
    BREAKER = "breaker"


class Effort(StrEnum):
    QUICK = "quick"
    CAREFUL = "careful"
    DEEP = "deep"


# Both default models accept all three of these levels.
THINKING = {Effort.QUICK: "low", Effort.CAREFUL: "medium", Effort.DEEP: "high"}
TRIES = {Effort.QUICK: 1, Effort.CAREFUL: 3, Effort.DEEP: 5}

FLASH = "gemini-3.8-flash"
LITE = "gemini-3.5-flash-lite"
COUNTS = {Who.SCOUT: 2, Who.BUILDER: 5, Who.BREAKER: 1}
MOST_OF_A_KIND = 6
DEFAULT_MODEL = {Who.ORBIT: FLASH, Who.BUILDER: FLASH, Who.SCOUT: LITE, Who.BREAKER: LITE}


class RoleSettings(Frozen):
    model: str
    effort: Effort
