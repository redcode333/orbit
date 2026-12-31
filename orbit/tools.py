"""A tool is a program that passed, kept with its contract and the cases it passed."""

from orbit.contract import Case, Contract
from orbit.memory.memory import Memory, SecretRefused
from orbit.memory.record import Kind, MemoryDown, Record
from orbit.models import Frozen
from orbit.numbers import built_in, hard_coded, quoted_in

# Pinecone limits what one record may carry.
MOST_CHARACTERS = 30_000
MOST_CASES = 20


class Tool(Frozen):
    contract: Contract
    program: str
    cases: tuple[Case, ...]

    def fitting(self, contract: Contract) -> tuple[Case, ...]:
        """The old cases that the new function can still be called with."""
        if contract.function != self.contract.function:
            return ()
        names = {field.name for field in contract.inputs}
        return tuple(case for case in self.cases if set(case.arguments()) <= names)


def baked_in(tool: Tool) -> list[str]:
    """Looked-up values written into the program, or into a rule as what to use by default."""
    words = quoted_in(tool.program, tool.contract.values)
    numbers = [*hard_coded(tool.program), *built_in(tool.contract.rules)]
    return list(dict.fromkeys([*numbers, *words]))


def describe(request: str, tool: Tool) -> str:
    """What it is searched by."""
    rules = " ".join(tool.contract.rules)
    return f"A program {tool.contract.signature()} for: {request} Rules: {rules}"[:2000]


async def find_tool(memory: Memory, request: str) -> tuple[Record, Tool] | None:
    found = await memory.recall(request, (Kind.TOOLS,))
    for record in found.records:
        try:
            return record, Tool.model_validate_json(record.data)
        except ValueError:
            continue
    return None


async def keep_tool(memory: Memory, job_id: str, request: str, tool: Tool) -> Record | None:
    """Save it, replacing an earlier tool for the same function.

    None if it could not be, or if a number that should be passed in is written into it.
    """
    if baked_in(tool):
        return None
    data = tool.model_copy(update={"cases": tool.cases[:MOST_CASES]}).model_dump_json()
    if len(data) > MOST_CHARACTERS:
        return None
    record = Record.new(
        text=describe(request, tool),
        kind=Kind.TOOLS,
        job_id=job_id,
        source="passed every case in a real run",
        proven=True,
    ).model_copy(update={"data": data})
    try:
        old = await find_tool(memory, request)
        if old and old[1].contract.function == tool.contract.function:
            record = record.model_copy(update={"replaces": old[0].id})
            await memory.replace(old[0], record)
        elif not await memory.save(record):
            return None
    except (MemoryDown, SecretRefused):
        return None
    return record
