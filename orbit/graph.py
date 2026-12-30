from collections.abc import Sequence, Set
from graphlib import CycleError, TopologicalSorter

from orbit.models import TaskSpec


class BadPlan(Exception):
    pass


def check_plan(specs: Sequence[TaskSpec], existing: Set[str]) -> None:
    """Raise unless every key is new, every dependency exists and there is no cycle."""
    keys = [spec.key for spec in specs]
    if len(set(keys)) != len(keys) or existing & set(keys):
        raise BadPlan("two tasks share a key")
    known = existing | set(keys)
    for spec in specs:
        if missing := set(spec.depends_on) - known:
            raise BadPlan(f"task {spec.key} depends on unknown task {sorted(missing)[0]}")
    try:
        TopologicalSorter({spec.key: spec.depends_on for spec in specs}).prepare()
    except CycleError as error:
        raise BadPlan("tasks depend on each other in a cycle") from error
