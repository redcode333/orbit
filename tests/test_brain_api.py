from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest

from orbit.api import create_app
from orbit.brain.brain import Brain
from orbit.brain.provider import ProviderError
from orbit.config import Limits
from orbit.engine import Engine
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.memory.record import Kind, Record

from .fake_model import FakeProvider
from .scripted import Scripted, one_round, succeed
from .server import serving

KEY = "owner-key-for-tests-only"


class World:
    def __init__(self, client: httpx.AsyncClient, provider: FakeProvider, memory: Memory) -> None:
        self.client = client
        self.provider = provider
        self.memory = memory


@pytest.fixture
async def world(tmp_path: Path) -> AsyncGenerator[World]:
    provider = FakeProvider()
    brain = Brain(provider, Limits())
    memory = Memory(LocalMemory(), "me")
    helpers = {role: Scripted(succeed) for role in ("scout", "builder", "breaker")}
    engine = Engine(tmp_path / "o.db", one_round(), helpers, Limits(), brain=brain)  # type: ignore[arg-type]
    app = create_app(engine, KEY, brain=brain, memory=memory)
    headers = {"Authorization": f"Bearer {KEY}"}
    async with serving(app) as url, httpx.AsyncClient(base_url=url, headers=headers) as client:
        yield World(client, provider, memory)
    await engine.close()


async def test_settings_can_be_read_and_changed(world: World) -> None:
    before = (await world.client.get("/settings")).json()
    assert before["builder"] == {
        "model": "gemini-3.8-flash",
        "effort": "medium",
        "tries": 3,
        "count": 5,
    }
    assert set(before) == {"orbit", "scout", "builder", "breaker"}
    changed = await world.client.put(
        "/settings/scout", json={"model": "gemini-3.8-flash", "effort": "high", "count": 6}
    )
    assert changed.json()["scout"] == {
        "model": "gemini-3.8-flash",
        "effort": "high",
        "tries": 3,
        "count": 6,
    }
    refused = await world.client.put("/settings/scout", json={"effort": "minimal"})
    assert refused.status_code == 422 and "low, medium, high" in refused.text


async def test_a_model_that_is_not_usable_cannot_be_chosen(world: World) -> None:
    body = {"model": "imaginary-model", "effort": "low"}
    assert (await world.client.put("/settings/scout", json=body)).status_code == 409


async def test_models_are_usable_only_if_the_connector_answers(world: World) -> None:
    listed = (await world.client.get("/models")).json()
    assert listed[0]["name"] == "gemini-3.8-flash" and listed[0]["usable"]
    assert listed[0]["levels"] == ["low", "medium", "high"]
    world.provider.broken = ProviderError("the connector is not connected")
    listed = (await world.client.get("/models")).json()
    assert listed and not any(model["usable"] for model in listed)
    assert "not connected" in listed[0]["why"]


async def test_memory_can_be_listed_searched_corrected_and_forgotten(world: World) -> None:
    record = Record.new(
        text="chiken is for meat eaters", kind=Kind.LESSONS, job_id="j", source="t", proven=True
    )
    await world.memory.save(record)
    at = f"/memory/lessons/{record.id}"
    assert (await world.client.get("/memory/lessons")).json()[0]["id"] == record.id
    found = await world.client.get("/memory/search", params={"q": "meat eaters"})
    assert [r["id"] for r in found.json()["records"]] == [record.id]
    fixed = await world.client.put(at, json={"text": "chicken is for meat eaters"})
    assert fixed.json()["text"] == "chicken is for meat eaters" and not fixed.json()["proven"]
    secret = await world.client.put(at, json={"text": "PASSWORD=hunter2hunter2"})
    assert secret.status_code == 422 and "hunter2" not in secret.text
    assert (await world.client.delete(at)).status_code == 204
    assert (await world.client.get("/memory/lessons")).json() == []


async def test_the_new_routes_need_the_owner_key(world: World) -> None:
    for path in ("/settings", "/models", "/memory/lessons"):
        refused = await world.client.get(path, headers={"Authorization": "Bearer nope"})
        assert refused.status_code == 401
