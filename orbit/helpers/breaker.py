"""Breaker sees the request, the program and its output, and tries to prove it wrong."""

from collections.abc import Sequence

from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.data import as_data
from orbit.helpers.common import SECONDS, describe, instructions
from orbit.helpers.results import Built, Verdict
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Task

BROKEN = 3


class Attack(BaseModel):
    attack: str


class Breaker:
    def __init__(self, brain: Brain) -> None:
        self.brain = brain

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        built = Built.model_validate_json(notes[0].text)
        model = self.brain.model(task.job_id, Who.BREAKER)
        tries = self.brain.tries(Who.BREAKER)
        asked = (
            f"The request: {task.brief.goal}\n\n"
            f"{as_data('main.py', built.program)}\n\n{as_data('what it printed', built.output)}"
        )
        prompt = asked
        for attempt in range(1, tries + 1):
            await tools.progress(f"writing nasty inputs, try {attempt} of {tries}")
            written = (await model.ask(prompt, Attack, system=instructions("breaker"))).value
            async with tools.copy("attack") as copy:
                await copy.put(
                    {"main.py": built.program.encode(), "attack.py": written.attack.encode()}
                )
                await tools.progress("attacking it in a different sealed copy")
                report = await copy.run(["python3", "attack.py"], SECONDS)
                name = copy.name
            # A program that reaches for keys or the network is broken whatever the status.
            misbehaved = report.flagged or report.stopped is not None
            # A claim that it is broken has to say what was wrong.
            silent = report.exit_code == BROKEN and not report.stdout.strip()
            attacked = "main" in written.attack and report.exit_code in (0, BROKEN) and not silent
            if misbehaved or attacked:
                verdict = Verdict(
                    held=not misbehaved and report.exit_code == 0,
                    exit_code=report.exit_code,
                    output=describe(report)[-3000:],
                    copy_name=name,
                )
                evidence = f"attack.py exited {report.exit_code} in {name}"
                return Done(result=verdict.model_dump_json(), evidence=evidence)
            prompt = (
                f"{asked}\n\nYour attack itself did not work. Fix it: it must import main and exit "
                f"0 or {BROKEN}, and say what was wrong before exiting {BROKEN}.\n"
                f"{as_data('your attack', written.attack)}\n"
                f"{as_data('what happened', describe(report))}"
                + ("\nIt printed nothing, so it showed no fault." if silent else "")
            )
        return Failed(why=f"no working attack after {tries} tries, so nothing was proven")
