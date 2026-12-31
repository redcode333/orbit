"""A program with a rate or price written into it is never saved: the number is passed in."""

import pytest

from orbit.contract import Contract, Field
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.memory.record import Kind
from orbit.numbers import hard_coded
from orbit.tools import Tool, keep_tool

PASSED_IN = """from decimal import Decimal, ROUND_HALF_UP
def total(amount, rate):
    if amount < 0 or rate < 0:
        raise ValueError("amount and rate must be 0 or more")
    full = Decimal(str(amount)) * (1 + Decimal(str(rate)) / 100)
    cents = full.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"total": round(float(cents), 2)}
"""


@pytest.mark.parametrize(
    "program",
    [
        "def total(amount, rate=20):\n    return amount * (1 + rate / 100)",
        "def total(amount, rate=None):\n    rate = 4.75 if rate is None else rate",
        "def total(amount):\n    return amount * 1.2",
        "def total(amount):\n    return amount * 20 / 100",
        "from decimal import Decimal\ndef total(amount):\n    return amount * Decimal('0.2')",
        "def total(count):\n    return count * 3.50",
        "def total(amount, rate=100):\n    return amount * rate",
        "PRICES = {'naan': 300}\ndef total(item):\n    return PRICES[item]",
        "def total(amount):\n    return amount *",
    ],
)
def test_a_number_written_into_the_code_is_found(program: str) -> None:
    assert hard_coded(program)


def test_rounding_and_percent_arithmetic_are_not_rates_or_prices() -> None:
    assert not hard_coded(PASSED_IN)


def tool(program: str, *rules: str) -> Tool:
    contract = Contract(
        function="total",
        inputs=(Field(name="amount", type="number", meaning="the bill"),),
        output="the total",
        rules=rules,
        examples=(),
    )
    return Tool(contract=contract, program=program, cases=())


async def test_a_program_with_a_rate_in_it_is_not_kept() -> None:
    memory = Memory(LocalMemory(), "owner")
    baked = tool("def total(amount, rate=20):\n    return amount * (1 + rate / 100)")
    assert await keep_tool(memory, "job", "add VAT", baked) is None
    # Nor is one whose rule would have the next program write the rate in.
    ruled = tool(PASSED_IN, "If no rate is given, the default is 20 percent.")
    assert await keep_tool(memory, "job", "add VAT", ruled) is None
    assert await memory.every(Kind.TOOLS) == []


async def test_a_program_that_is_passed_its_rate_is_kept() -> None:
    memory = Memory(LocalMemory(), "owner")
    assert await keep_tool(memory, "job", "add VAT", tool(PASSED_IN, "Add the rate given."))
    assert len(await memory.every(Kind.TOOLS)) == 1
