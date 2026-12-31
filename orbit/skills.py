"""Skills the owner kept after seeing what they did. A skill is words a Builder is given to read.

A script that comes with one is only ever run in a sealed copy, to see what it reaches for.
"""

import json

from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.models import Frozen

CHOOSE = "Which skill should I try? Press Try under it, or type a different search."
KEEP = "Keep this skill? Press Keep, or type no."
MOST_KEPT = 8


class Kept(Frozen):
    name: str
    about: str
    text: str


class Search(BaseModel):
    query: str


def kept_skills(brain: Brain) -> tuple[Kept, ...]:
    row = brain.store.db.one("select value from options where name='skills'")
    return tuple(Kept.model_validate(s) for s in json.loads(row["value"])) if row else ()


def keep_skill(brain: Brain, skill: Kept) -> None:
    """The newest few are kept; one of the same name is replaced."""
    others = [s for s in kept_skills(brain) if s.name != skill.name]
    kept = [skill, *others][:MOST_KEPT]
    brain.option("skills", json.dumps([s.model_dump() for s in kept]))
