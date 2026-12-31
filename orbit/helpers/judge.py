"""Plain code runs every case on every program in a fresh copy, and ranks them.

A case that anything fails is first checked against its rule, by asking what the rule requires
without showing anyone's answer. If that does not agree with the case, the case does not count.
"""

import asyncio
import json
from collections.abc import Sequence

from pydantic import BaseModel

from orbit.board import Board, Lesson
from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.check import check
from orbit.contract import Case, Contract, same
from orbit.helpers.common import instructions
from orbit.helpers.harness import Ran, judge_case, run_cases, told
from orbit.helpers.results import Built, Cases, Fault, Judged, Scored
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Role, Task
from orbit.numbers import gamed
from orbit.tools import Tool


class Ruling(BaseModel):
    number: int
    rule_applies: bool
    error: bool
    expected_json: str


class Rulings(BaseModel):
    rulings: list[Ruling]


def agrees(case: Case, ruling: Ruling) -> bool:
    if not ruling.rule_applies or ruling.error != case.error:
        return False
    if case.error:
        return True
    try:
        return same(json.loads(case.expected), json.loads(ruling.expected_json))
    except ValueError:
        return False


class Judge:
    def __init__(self, brain: Brain, board: Board | None = None) -> None:
        self.brain = brain
        self.board = board or Board(brain)

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        if task.brief.script:
            await tools.progress("running your program sealed, and watching it")
            async with tools.copy("check") as copy:
                found = await check(copy, task.brief.script, task.brief.language)
            return Done(result=found, evidence=f"watched in {copy.name}")
        contract = Contract.model_validate_json(task.brief.contract)
        programs: dict[str, str] = {}
        cases = {case.id: case for case in contract.examples}
        if task.brief.cases:
            cases |= {c.id: c for c in Cases.model_validate_json(task.brief.cases).cases}
        for note in notes:
            if note.helper == Role.BUILDER:
                built = Built.model_validate_json(note.text)
                programs[built.name] = built.program
            elif note.helper == Role.BREAKER:
                cases |= {c.id: c for c in Cases.model_validate_json(note.text).cases}
        if task.brief.tool:
            tool = Tool.model_validate_json(task.brief.tool)
            programs["Memory"] = tool.program
            old = tool.fitting(contract)
            cases |= {case.id: case for case in old if case.id not in cases}
            await tools.progress(f"testing the program from memory, with {len(old)} old cases")
        if not programs or not cases:
            return Failed(why="there is nothing to judge")
        every = list(cases.values())
        for name, program in list(programs.items()):
            if heart := gamed(program, every, contract.rules):
                del programs[name]
                numbers = ", ".join(heart)
                await tools.progress(f"{name} is out: it has {numbers} from the tests in its code")
        if not programs:
            return Failed(why="every program wrote the tests' own numbers into its code")
        await tools.progress(f"running {len(every)} cases on {len(programs)} programs")

        async def run_one(program: str) -> Ran:
            async with tools.copy("judge") as copy:
                return await run_cases(copy, program, contract.function, every)

        ran = dict(
            zip(programs, await asyncio.gather(*map(run_one, programs.values())), strict=True)
        )
        checked = set(task.brief.checked)
        disputed = [
            case
            for place, case in enumerate(every)
            if case.id not in checked
            and not all(judge_case(case, r.results[place]) for r in ran.values())
        ]
        refused = await self._refused(task.job_id, contract, disputed)
        for case in disputed:
            if case.id in refused:
                await tools.progress(
                    f"dropped a case rule {case.rule} does not support: "
                    f"{case.given} -> {case.wanted()}"
                )
        kept = [case for case in every if case.id not in refused]
        ranked: list[Scored] = []
        for name, program in programs.items():
            faults = tuple(
                Fault(case=case, got=told(ran[name].results[place]))
                for place, case in enumerate(every)
                if case.id not in refused and not judge_case(case, ran[name].results[place])
            )
            ranked.append(
                Scored(
                    name=name,
                    program=program,
                    passed=len(kept) - len(faults),
                    total=len(kept),
                    seconds=ran[name].report.seconds,
                    faults=faults,
                )
            )
        ranked.sort(key=Scored.rank)
        for fault in ranked[0].faults[:3]:
            lesson = Lesson(
                case=f"{contract.function}(**{fault.case.given})",
                wrong=f"the best program {fault.got} but rule {fault.case.rule} "
                f"requires {fault.case.wanted()}",
            )
            await self.board.tell(task.job_id, "Judge 1", Role.JUDGE, lesson)
        for place, scored in enumerate(ranked, 1):
            await tools.progress(
                f"{place}. {scored.name} passed {scored.passed} of {scored.total} "
                f"in {scored.seconds:.2f}s"
            )
        answer = ""
        best = ranked[0]
        if contract.asked and best.total and best.passed == best.total:
            answer = await self._answer(contract, best.program, tools)
        judged = Judged(
            ranked=tuple(ranked),
            cases=tuple(kept),
            checked=tuple(checked | {c.id for c in disputed if c.id not in refused}),
            dropped=len(refused),
            answer=answer,
        )
        evidence = f"{best.name} passed {best.passed} of {best.total} cases"
        return Done(result=judged.model_dump_json(), evidence=evidence)

    async def _answer(self, contract: Contract, program: str, tools: Tools) -> str:
        """Run the program that passed on the request's own numbers, in a copy of its own."""
        asked = Case.make(given=json.loads(contract.asked), expected=None, error=False, rule=0)
        await tools.progress("running the best program on your numbers")
        async with tools.copy("answer") as copy:
            ran = await run_cases(copy, program, contract.function, [asked])
        return json.dumps(ran.results[0])

    async def _refused(self, job_id: str, contract: Contract, cases: list[Case]) -> set[str]:
        if not cases:
            return set()
        asked = "\n".join(
            f"{n}. rule {case.rule}: {contract.function}(**{case.given})"
            for n, case in enumerate(cases, 1)
        )
        prompt = f"The contract:\n{contract.text(examples=False)}\n\nThe calls:\n{asked}"
        model = self.brain.model(job_id, Who.ORBIT)
        answer = (await model.ask(prompt, Rulings, system=instructions("ruling"))).value
        rulings = {ruling.number: ruling for ruling in answer.rulings}
        return {
            case.id
            for n, case in enumerate(cases, 1)
            if n not in rulings or not agrees(case, rulings[n])
        }
