"""Breaker sees the contract and the programs, and writes cases meant to break them."""

import json
from collections.abc import Sequence
from typing import Any, cast

from pydantic import BaseModel

from orbit.board import Board, Lesson
from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.contract import Case, Contract
from orbit.data import as_data
from orbit.helpers.common import instructions
from orbit.helpers.harness import judge_case, run_cases, told
from orbit.helpers.results import Built, Cases
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Role, Task
from orbit.store import name_of

MOST_CASES = 12
MOST_PROGRAMS = 3


class Written(BaseModel):
    input_json: str
    error: bool
    expected_json: str
    rule: int


class Attack(BaseModel):
    cases: list[Written]


def usable(written: Sequence[Written], contract: Contract) -> tuple[Case, ...]:
    """Only cases that name a real rule and call the function the contract describes."""
    names = {field.name for field in contract.inputs}
    cases: dict[str, Case] = {}
    for item in written[:MOST_CASES]:
        try:
            given: object = json.loads(item.input_json)
            expected: object = None if item.error else json.loads(item.expected_json)
        except ValueError:
            continue
        if not 1 <= item.rule <= len(contract.rules) or not isinstance(given, dict):
            continue
        if not set(cast("dict[str, Any]", given)) <= names:
            continue
        case = Case.make(
            given=cast("object", given), expected=expected, error=item.error, rule=item.rule
        )
        cases[case.id] = case
    return tuple(cases.values())


class Breaker:
    def __init__(self, brain: Brain, board: Board | None = None) -> None:
        self.brain = brain
        self.board = board or Board(brain)

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        contract = Contract.model_validate_json(task.brief.contract)
        programs = [Built.model_validate_json(note.text) for note in notes][:MOST_PROGRAMS]
        model = self.brain.model(task.job_id, Who.BREAKER, name_of(task.key))
        parts = [f"The request: {task.brief.goal}", f"The contract:\n{contract.text()}"]
        if task.brief.approach:
            parts.append(f"Look especially at: {task.brief.approach}")
        parts += [as_data(f"program {n}", built.program) for n, built in enumerate(programs, 1)]
        name = name_of(task.key)
        shared = await self.board.ask(task.job_id, name, Role.BREAKER, contract.text())
        if shared:
            parts.append(as_data("what others have found", "\n".join(shared)))
        await tools.progress("writing cases to break it")
        async with tools.copy("attack") as copy:
            attack = await model.ask("\n\n".join(parts), Attack, system=instructions("breaker"))
            cases = usable(attack.value.cases, contract)
            if not cases:
                return Failed(why="no case named a rule and fitted the function")
            for built in programs:
                ran = await run_cases(copy, built.program, contract.function, cases)
                missed = [
                    (case, told(got))
                    for case, got in zip(cases, ran.results, strict=True)
                    if not judge_case(case, got)
                ]
                await tools.progress(
                    f"{built.name} missed {len(missed)} of {len(cases)} of my cases"
                )
                for case, got in missed[:1]:
                    lesson = Lesson(
                        case=f"{contract.function}(**{case.given})",
                        wrong=f"a program {got} where I expect {case.wanted()} (rule {case.rule})",
                    )
                    await self.board.tell(task.job_id, name, Role.BREAKER, lesson)
        evidence = f"{len(cases)} cases run in {copy.name}"
        return Done(result=Cases(cases=cases).model_dump_json(), evidence=evidence)
