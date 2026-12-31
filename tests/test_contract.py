import json

from orbit.contract import Case, Contract, Field, same
from orbit.helpers.common import without_comments
from orbit.helpers.harness import judge_case, run_cases

from .local_lab import LocalLab

CONTRACT = Contract(
    function="split",
    inputs=(Field(name="total", type="number", meaning="the bill"),),
    output="what each pays",
    rules=("Two people share equally.", "A negative total is refused."),
    examples=(),
)


def case(given: object, expected: object = None, *, error: bool = False, rule: int = 1) -> Case:
    return Case.make(given={"total": given}, expected=expected, error=error, rule=rule)


def test_answers_are_compared_by_value_with_money_tolerance() -> None:
    assert same({"a": 5, "b": [1.0, "x"]}, {"a": 5.001, "b": [1, "x"]})
    assert not same({"a": 5}, {"a": 5.02})
    assert not same({"a": 5}, {"a": 5, "b": 0})
    assert not same(True, 1)


def test_the_text_numbers_the_rules() -> None:
    assert "1. Two people share equally.\n2. A negative total" in CONTRACT.text()


def test_a_case_id_depends_on_what_is_asked() -> None:
    assert case(1, 2).id == case(1, 2).id != case(1, 3).id


async def test_cases_are_run_and_judged_outside_the_program() -> None:
    program = """
print("noise")
def split(total):
    if total < 0:
        raise ValueError("no")
    if total == 7:
        raise KeyError("boom")
    return total / 2
"""
    cases = (case(10, 5), case(-1, error=True, rule=2), case(7, 3.5), case(8, 1))
    async with LocalLab().copy("j", "judge") as copy:
        ran = await run_cases(copy, program, "split", cases)
    assert [judge_case(c, got) for c, got in zip(cases, ran.results, strict=True)] == [
        True,
        True,
        False,
        False,
    ]
    assert ran.results[3] == {"value": 4.0} and ran.results[2] == {"raised": "KeyError"}


async def test_the_expected_answers_never_enter_the_copy() -> None:
    program = "import pathlib\ndef split(total):\n    return pathlib.Path('cases.json').read_text()"
    cases = (case(1, "very-secret-answer"),)
    async with LocalLab().copy("j", "judge") as copy:
        ran = await run_cases(copy, program, "split", cases)
    assert "very-secret-answer" not in json.dumps(ran.results)


async def test_a_program_that_does_not_load_fails_every_case() -> None:
    async with LocalLab().copy("j", "judge") as copy:
        ran = await run_cases(copy, "def split(:", "split", (case(1, 1), case(2, 2)))
    assert [r["raised"] for r in ran.results] == ["SyntaxError", "SyntaxError"]


def test_comments_and_docstrings_are_removed() -> None:
    code = '"""why"""\ndef f():\n    """because"""\n    return 1  # trust me'
    cleaned = without_comments(code)
    assert "why" not in cleaned and "because" not in cleaned and "trust" not in cleaned


def test_only_text_that_had_to_be_looked_up_counts_as_missing() -> None:
    contract = Contract(
        function="f",
        inputs=(
            Field(name="version", type="string", meaning="the newest release"),
            Field(name="style", type="string", meaning="how to write it, optional"),
            Field(name="count", type="integer", meaning="how many"),
        ),
        output="",
        rules=(),
        examples=(),
        asked='{"other": 1}',
        looked_up=("version",),
    )
    assert contract.unfilled() == ["count", "version"]
