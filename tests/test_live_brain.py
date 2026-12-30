"""Real Gemini and Pinecone, through the bridge. uv run pytest -m live"""

import asyncio
import secrets
import time
from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.brain.gemini import FLASH, LITE, Gemini
from orbit.brain.provider import Ask
from orbit.bridge.connect import gateway, listed
from orbit.config import load_limits
from orbit.contract import Contract, Field
from orbit.db import Database
from orbit.helpers.coordinator import Swarm
from orbit.memory.memory import Memory
from orbit.memory.pinecone import Pinecone
from orbit.memory.record import Kind, Record
from orbit.paths import data_dir
from orbit.store import Store
from orbit.tools import Tool

pytestmark = pytest.mark.live
ENV = data_dir() / ".env"


class Sum(BaseModel):
    total: int


@pytest.fixture
async def connectors() -> AsyncGenerator[tuple[httpx.AsyncClient, str, dict[str, str]]]:
    async with httpx.AsyncClient() as http, gateway(ENV, http) as base:
        yield http, base, await listed(http, base)


async def test_both_models_are_live_and_one_answers_in_json(
    connectors: tuple[httpx.AsyncClient, str, dict[str, str]],
) -> None:
    http, _, found = connectors
    gemini = Gemini(found["gemini"], http)
    assert {FLASH, LITE} <= set(await gemini.models())
    ask = Ask(
        model=LITE,
        system="",
        prompt="What is 2 + 3?",
        thinking="low",
        schema_=Sum.model_json_schema(),
    )
    raw = await gemini.send(ask)
    assert Sum.model_validate_json(raw.text).total == 5 and raw.output_tokens


async def test_only_the_two_connectors_pass(
    connectors: tuple[httpx.AsyncClient, str, dict[str, str]],
) -> None:
    http, base, found = connectors
    assert {"gemini", "pinecone"} <= set(found)
    for path in ("/box/anything", "/gemini/another-id/v1beta/models", "/gemini/%2e%2e/box"):
        response = await http.get(base + path)
        assert response.status_code in (403, 404), path


async def test_saved_found_and_really_forgotten(
    connectors: tuple[httpx.AsyncClient, str, dict[str, str]],
) -> None:
    http, _, found = connectors
    pinecone = Pinecone(found["pinecone"], http)
    await pinecone.ensure_index()
    owner = f"test{secrets.token_hex(4)}"
    memory = Memory(pinecone, owner)
    record = Record.new(
        text="A vegetarian does not pay for the chicken.",
        kind=Kind.LESSONS,
        job_id="live",
        source="test",
        proven=True,
    )
    space = f"o-{owner}-lessons"

    async def stored(until_there: bool) -> list[Record]:
        deadline = time.monotonic() + 30
        while True:
            records = await pinecone.search(space, "who pays for chicken", 3)
            if bool(records) == until_there or time.monotonic() > deadline:
                return records
            await asyncio.sleep(1)

    try:
        assert await memory.save(record, None)
        assert [r.id for r in await stored(True)] == [record.id]
        await memory.forget(Kind.LESSONS, record.id)
        assert await stored(False) == []
        assert await pinecone.every(space) == []
    finally:
        await pinecone.delete(space, [record.id])


async def test_meat_is_any_meat_even_after_a_job_about_chicken(
    connectors: tuple[httpx.AsyncClient, str, dict[str, str]], tmp_path: Path
) -> None:
    http, _, found = connectors
    brain = Brain(Gemini(found["gemini"], http), load_limits(Path("orbit.toml")))
    brain.attach(Store(Database(tmp_path / "o.db")))
    swarm = Swarm(brain)
    job_id = brain.store.create_job(
        "Work out what each friend owes for our meal. One of us eats no meat, so they must not "
        "be charged for the meat dishes."
    )
    earlier = Contract(
        function="split_dinner_bill",
        inputs=(
            Field(name="items", type="list", meaning="each has name, price, boolean is_chicken"),
            Field(name="vegetarians", type="list", meaning="diners who do not pay for chicken"),
        ),
        output="what each diner owes",
        rules=("Vegetarians pay for no chicken item.",),
        examples=(),
    )
    tool = Tool(contract=earlier, program="", cases=())
    plan = await swarm._write_contract(  # pyright: ignore[reportPrivateUsage]
        brain.store.job(job_id), (), tool
    )
    assert not plan.words_lost() and "meat" in " ".join(plan.words).lower()
    assert "chicken" not in " ".join([*plan.rules, *(f.name for f in plan.inputs)]).lower()
