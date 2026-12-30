import pytest

from orbit.graph import BadPlan, check_plan
from orbit.models import Brief, Role, TaskSpec


def spec(key: str, *depends_on: str) -> TaskSpec:
    brief = Brief(goal="g", bring_back="b", stop_when="s")
    return TaskSpec(key=key, helper=Role.SCOUT, brief=brief, depends_on=depends_on)


def test_a_chain_and_an_earlier_task_are_fine() -> None:
    check_plan([spec("a", "old"), spec("b", "a")], existing={"old"})


@pytest.mark.parametrize(
    "plan",
    [
        [spec("a", "a")],
        [spec("a", "b"), spec("b", "a")],
        [spec("a", "c"), spec("b", "a"), spec("c", "b")],
        [spec("a", "nowhere")],
        [spec("a"), spec("a")],
        [spec("old")],
    ],
    ids=["self", "pair", "ring", "unknown", "twice", "reused"],
)
def test_bad_plans_are_rejected(plan: list[TaskSpec]) -> None:
    with pytest.raises(BadPlan):
        check_plan(plan, existing={"old"})
