"""Real Gemini and Pinecone, through the bridge. uv run pytest -m live"""

import asyncio
import secrets
import time
from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from orbit.brain.gemini import Gemini
from orbit.brain.provider import Ask
from orbit.brain.settings import FLASH, LITE
from orbit.bridge.connect import gateway, listed
from orbit.memory.memory import Memory
from orbit.memory.pinecone import Pinecone
from orbit.memory.record import Kind, Record

pytestmark = pytest.mark.live
ENV = Path(__file__).parent.parent / ".env"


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
    assert set(found) == {"gemini", "pinecone"}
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
