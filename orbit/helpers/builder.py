"""Builder writes the contract's function, runs the examples in its own copy and fixes it."""

from collections.abc import Sequence

from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.contract import Contract
from orbit.data import as_data
from orbit.helpers.common import instructions, without_comments
from orbit.helpers.harness import judge_case, run_cases, told
from orbit.helpers.results import Built, Facts
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, NewFinding, Outcome, Role, Task
from orbit.store import name_of


class Program(BaseModel):
    program: str
    changed: str


def _prompt(task: Task, contract: Contract, notes: Sequence[Finding]) -> str:
    parts = [f"The job: {task.brief.goal}", f"The contract:\n{contract.text()}"]
    if task.brief.approach:
        parts.append(f"Solve it this way: {task.brief.approach}")
    if task.brief.remembered:
        parts.append(as_data("lessons from earlier jobs", "\n".join(task.brief.remembered)))
    for note in notes:
        if note.helper == Role.SCOUT:
            facts = Facts.model_validate_json(note.text)
            parts.append(as_data("facts found by Scout", facts.facts))
        else:
            part = Built.model_validate_json(note.text)
            parts.append(as_data(f"part written by {part.name}", part.program))
    if task.brief.start:
        parts.append(as_data("a program to start from and improve", task.brief.start))
    if task.brief.faults:
        parts.append(as_data("cases that program gets wrong; fix them", task.brief.faults))
    return "\n\n".join(parts)


class Builder:
    def __init__(self, brain: Brain) -> None:
        self.brain = brain

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        contract = Contract.model_validate_json(task.brief.contract)
        model = self.brain.model(task.job_id, Who.BUILDER)
        tries = self.brain.tries(Who.BUILDER)
        name = name_of(task.key)
        asked = _prompt(task, contract, notes)
        prompt = asked
        best: Built | None = None
        why = "it wrote nothing"
        async with tools.copy("build") as copy:
            for attempt in range(1, tries + 1):
                await tools.progress(f"writing the program, try {attempt} of {tries}")
                written = (await model.ask(prompt, Program, system=instructions("builder"))).value
                # A part is not the whole function, so only its loading can be checked.
                examples = () if task.brief.part else contract.examples
                ran = await run_cases(copy, written.program, contract.function, examples)
                wrong = [
                    f"{contract.function}(**{case.given}) should {case.wanted()}, but {told(got)}"
                    for case, got in zip(examples, ran.results, strict=True)
                    if not judge_case(case, got)
                ]
                if task.brief.part and ran.report.exit_code:
                    wrong = [ran.report.stderr[-600:] or "it could not be run"]
                total = len(examples)
                passed = total - len(wrong)
                await tools.progress(f"try {attempt} passed {passed} of {total} examples")
                # A program that cannot even be called is not worth handing on.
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
                await tools.post(NewFinding(text=f"try {attempt}: {why}"))
                prompt = (
                    f"{asked}\n\nYour last try was wrong. Fix it.\n"
                    f"{as_data('your last program', written.program)}\n"
                    f"{as_data('what was wrong', chr(10).join(wrong[:5]))}"
                )
        if best is None:
            return Failed(why=f"no working program after {tries} tries ({why[:200]})")
        evidence = f"passed {best.passed} of {best.total} examples in {copy.name}"
        return Done(result=best.model_dump_json(), evidence=evidence)
