"""Builder writes the contract's function, runs the examples in its own copy and fixes it."""

from collections.abc import Sequence

from pydantic import BaseModel

from orbit.board import Board, Lesson
from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.contract import Case, Contract
from orbit.data import as_data
from orbit.helpers.common import instructions, without_comments
from orbit.helpers.harness import judge_case, run_cases, told
from orbit.helpers.results import Built, Cases, Facts
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Role, Task
from orbit.numbers import gamed
from orbit.store import name_of
from orbit.tools import Tool
from orbit.tries import Draft, Tried, broken


class Program(BaseModel):
    program: str
    changed: str


def _prompt(task: Task, contract: Contract, notes: Sequence[Finding]) -> str:
    parts = [f"The job: {task.brief.goal}", f"The contract:\n{contract.text()}"]
    if task.brief.approach:
        parts.append(f"Solve it this way: {task.brief.approach}")
    for note in notes:
        if note.helper == Role.SCOUT:
            facts = Facts.model_validate_json(note.text)
            parts.append(as_data("facts found by Scout", facts.facts))
        else:
            part = Built.model_validate_json(note.text)
            parts.append(as_data(f"part written by {part.name}", part.program))
    if task.brief.start:
        parts.append(as_data("a program to start from and improve", task.brief.start))
    elif task.brief.tool:
        tool = Tool.model_validate_json(task.brief.tool)
        parts.append(as_data("a tested program from an earlier job, to improve", tool.program))
    if task.brief.faults:
        parts.append(as_data("cases that program gets wrong; fix them", task.brief.faults))
    return "\n\n".join(parts)


def _lesson(contract: Contract, case: Case, got: str, fix: str) -> Lesson:
    return Lesson(
        case=f"{contract.function}(**{case.given})",
        wrong=f"a program {got} but rule {case.rule} requires {case.wanted()}",
        fix=" ".join(fix.split())[:300],
    )


def _faults(task: Task, cases: Sequence[Case]) -> list[tuple[Case, str]]:
    """The cases this builder was sent back to fix."""
    if not task.brief.faults:
        return []
    examples = {case.id for case in Contract.model_validate_json(task.brief.contract).examples}
    return [(case, "failed") for case in cases if case.id not in examples]


class Builder:
    def __init__(self, brain: Brain, board: Board | None = None) -> None:
        self.brain = brain
        self.board = board or Board(brain)

    async def _try(self, task: Task, tools: Tools) -> Outcome:
        """One answer of several. Plain code says whether it can be offered."""
        kind = task.brief.tries
        model = self.brain.model(task.job_id, Who.BUILDER, name_of(task.key))
        asked = (
            f"The request: {task.brief.goal}\nMake: {kind}\nYour direction: {task.brief.approach}"
        )
        if task.brief.guide:
            asked += "\n\n" + as_data("a guide the owner chose", task.brief.guide)
        why = ""
        for attempt in (1, 2):
            await tools.progress(f"making a try, {attempt} of 2")
            again = f"\n\nYour last one was refused: {why}. Make another." if why else ""
            draft = (await model.ask(asked + again, Draft, system=instructions("tries"))).value
            why = broken(kind, draft.body, task.brief.goal)
            if not why:
                made = Tried(
                    name=name_of(task.key),
                    title=" ".join(draft.title.split())[:40] or "A try",
                    body=draft.body.strip(),
                    kind="page" if kind == "page" else "words",
                    trial=task.brief.trial,
                )
                return Done(result=made.model_dump_json(), evidence="passed the plain checks")
        return Failed(why=f"my try was broken: {why}")

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        if task.brief.tries:
            return await self._try(task, tools)
        contract = Contract.model_validate_json(task.brief.contract)
        model = self.brain.model(task.job_id, Who.BUILDER, name_of(task.key))
        tries = self.brain.tries(Who.BUILDER)
        name = name_of(task.key)
        asked = _prompt(task, contract, notes)
        fixed: tuple[Case, ...] = ()
        if task.brief.cases:
            fixed = Cases.model_validate_json(task.brief.cases).cases
        # A part is not the whole function, so only its loading can be checked.
        cases = () if task.brief.part else (*contract.examples, *fixed)
        again = ""
        best: Built | None = None
        why = "it wrote nothing"
        missed: list[tuple[Case, str]] = []
        async with tools.copy("build") as copy:
            for attempt in range(1, tries + 1):
                about = f"{contract.signature()} {' '.join(contract.rules)} {why}"
                shared = await self.board.ask(task.job_id, name, Role.BUILDER, about)
                prompt = asked + again
                if shared:
                    prompt += "\n\n" + as_data("what others have found", "\n".join(shared))
                await tools.progress(f"writing the program, try {attempt} of {tries}")
                written = (await model.ask(prompt, Program, system=instructions("builder"))).value
                ran = await run_cases(copy, written.program, contract.function, cases)
                failed = [
                    (case, told(got))
                    for case, got in zip(cases, ran.results, strict=True)
                    if not judge_case(case, got)
                ]
                wrong = [
                    f"{contract.function}(**{case.given}) should {case.wanted()}, but {got}"
                    for case, got in failed
                ]
                if task.brief.part and ran.report.exit_code:
                    wrong = [ran.report.stderr[-600:] or "it could not be run"]
                if heart := gamed(written.program, cases, contract.rules):
                    why = f"it wrote the tests' own numbers ({', '.join(heart)}) into its code"
                    await tools.progress(f"try {attempt} does not count: {why}")
                    again = (
                        f"\n\nYour last try was refused: {why}. Work every answer out from the "
                        "inputs. If a test's expected answer breaks the rules, leave it failing."
                    )
                    continue
                total = len(cases)
                passed = total - len(wrong)
                await tools.progress(f"try {attempt} passed {passed} of {total} cases")
                # What was wrong before and is right now, in a real run.
                still = {case.id for case, _ in failed}
                for case, got in missed or _faults(task, cases):
                    if case.id not in still and ran.report.exit_code == 0:
                        lesson = _lesson(contract, case, got, written.changed)
                        await self.board.tell(task.job_id, name, Role.BUILDER, lesson, proven=True)
                        break
                missed = failed
                loads = not wrong if task.brief.part else passed > 0
                if loads and (best is None or passed > best.passed):
                    best = Built(
                        name=name,
                        program=without_comments(written.program),
                        passed=passed,
                        total=total,
                        tries=attempt,
                        changed=written.changed[:500],
                    )
                if not wrong:
                    break
                why = wrong[0]
                if failed:
                    lesson = _lesson(contract, failed[0][0], failed[0][1], "")
                    await self.board.tell(task.job_id, name, Role.BUILDER, lesson)
                again = (
                    "\n\nYour last try was wrong. Fix it.\n"
                    f"{as_data('your last program', written.program)}\n"
                    f"{as_data('what was wrong', chr(10).join(wrong[:5]))}"
                )
        if best is None:
            return Failed(why=f"no working program after {tries} tries ({why[:200]})")
        evidence = f"passed {best.passed} of {best.total} examples in {copy.name}"
        return Done(result=best.model_dump_json(), evidence=evidence)
