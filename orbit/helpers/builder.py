"""Builder writes a program and its checks, runs them in a sealed copy and fixes what fails."""

from collections.abc import Sequence

from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.data import as_data
from orbit.helpers.common import SECONDS, describe, instructions, passed, without_comments
from orbit.helpers.results import Built
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, NewFinding, Outcome, Task


class Program(BaseModel):
    program: str
    checks: str


def _prompt(task: Task, notes: Sequence[Finding]) -> str:
    parts = [f"The job: {task.brief.goal}"]
    if task.brief.remembered:
        parts.append(as_data("lessons from earlier jobs", "\n".join(task.brief.remembered)))
    parts += [as_data("facts found by Scout", note.text) for note in notes]
    parts += [f"The owner was asked: {a.question}\nThey said: {a.answer}" for a in task.answers]
    return "\n\n".join(parts)


class Builder:
    def __init__(self, brain: Brain) -> None:
        self.brain = brain

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        model = self.brain.model(task.job_id, Who.BUILDER)
        tries = self.brain.tries(Who.BUILDER)
        asked = _prompt(task, notes)
        prompt = asked
        why = ""
        for attempt in range(1, tries + 1):
            await tools.progress(f"writing the program, try {attempt} of {tries}")
            written = (await model.ask(prompt, Program, system=instructions("builder"))).value
            files = {"main.py": written.program.encode(), "checks.py": written.checks.encode()}
            async with tools.copy("build and check") as copy:
                await copy.put(files)
                await tools.progress("running the checks in a sealed copy")
                checked = await copy.run(["python3", "checks.py"], SECONDS)
                report = checked
                if passed(checked):
                    report = await copy.run(["python3", "main.py"], SECONDS)
                name = copy.name
            # Checks that never touch the program would pass whatever it did.
            tested = "main" in written.checks and "assert" in written.checks
            if passed(checked) and passed(report) and tested:
                built = Built(
                    program=without_comments(written.program),
                    output=report.stdout[-3000:],
                    checks_exit=checked.exit_code,
                    copy_name=name,
                    tries=attempt,
                )
                evidence = f"checks.py and main.py both exited 0 in {name}"
                return Done(result=built.model_dump_json(), evidence=evidence)
            found = describe(report) if tested else "checks.py must import main and use assert"
            why = found.splitlines()[0]
            await tools.post(NewFinding(text=f"try {attempt} failed: {found[-600:]}"))
            prompt = (
                f"{asked}\n\nYour last try failed. Fix it.\n"
                f"{as_data('your last program', written.program)}\n"
                f"{as_data('your last checks', written.checks)}\n"
                f"{as_data('what happened', found)}"
            )
        return Failed(why=f"the program still failed after {tries} tries ({why})")
