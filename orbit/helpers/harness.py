"""Runs contract cases against a program in a sealed copy and judges them out here.

Only the inputs go into the copy, so a program cannot read the answers it is meant to give.
"""

import json
import secrets
from collections.abc import Sequence
from typing import Any

from orbit.contract import Case, same
from orbit.helpers.common import SECONDS
from orbit.interfaces import SealedCopy
from orbit.lab.report import Report
from orbit.models import Frozen

RUNNER = """\
import json, sys
function, mark = json.load(open("cases.json"))[:2]
def out(results):
    sys.__stdout__.write("\\n" + mark + json.dumps(results) + "\\n")
inputs = json.load(open("cases.json"))[2]
try:
    import main
    call = getattr(main, function)
except BaseException as error:
    out([{"raised": type(error).__name__}] * len(inputs))
    sys.exit(0)
results = []
for given in inputs:
    try:
        results.append({"value": json.loads(json.dumps(call(**given)))})
    except BaseException as error:
        results.append({"raised": type(error).__name__})
out(results)
"""


class Ran(Frozen):
    results: tuple[dict[str, Any], ...]
    report: Report


async def run_cases(copy: SealedCopy, program: str, function: str, cases: Sequence[Case]) -> Ran:
    mark = f"@@{secrets.token_hex(8)}@@"
    asked = [function, mark, [case.arguments() for case in cases]]
    await copy.put(
        {
            "main.py": program.encode(),
            "harness.py": RUNNER.encode(),
            "cases.json": json.dumps(asked).encode(),
        }
    )
    report = await copy.run(["python3", "harness.py"], SECONDS)
    results: list[dict[str, Any]] = [{"raised": "NoAnswer"}] * len(cases)
    for line in report.stdout.splitlines():
        if line.startswith(mark):
            results = json.loads(line.removeprefix(mark))
    # A program that reaches for keys or the network passes nothing.
    if report.flagged or report.stopped is not None:
        results = [{"raised": "Misbehaved"}] * len(cases)
    return Ran(results=tuple(results), report=report)


def judge_case(case: Case, got: dict[str, Any]) -> bool:
    if case.error:
        return got.get("raised") == "ValueError"
    return "value" in got and same(json.loads(case.expected), got["value"])


def told(got: dict[str, Any]) -> str:
    return f"raised {got['raised']}" if "raised" in got else json.dumps(got["value"])[:600]
