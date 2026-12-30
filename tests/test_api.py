import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from orbit.api import create_app
from orbit.engine import Engine
from orbit.interfaces import Tools
from orbit.models import Done, Finding, Outcome, Question, Task

from .scripted import make_engine, one_round, spec, until
from .server import serving

KEY = "test-owner-key-0123456789"
AUTH = {"Authorization": f"Bearer {KEY}"}


async def asks_once(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    if not task.answers:
        return Question(text="Which?")
    return Done(result=task.answers[0].answer)


@asynccontextmanager
async def running(tmp_path: Path) -> AsyncGenerator[tuple[httpx.AsyncClient, Engine]]:
    engine = make_engine(tmp_path / "o.db", one_round(spec("a")), scout=asks_once)
    async with (
        serving(create_app(engine, KEY)) as url,
        httpx.AsyncClient(base_url=url, headers=AUTH, timeout=5) as client,
    ):
        try:
            yield client, engine
        finally:
            await engine.close()


async def state_of(client: httpx.AsyncClient, job_id: str, wanted: str) -> None:
    async with asyncio.timeout(5):
        while (await client.get(f"/jobs/{job_id}")).json()["state"] != wanted:  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def read_events(client: httpx.AsyncClient, count: int, after: int | None = None) -> list[int]:
    headers = {} if after is None else {"Last-Event-ID": str(after)}
    ids: list[int] = []
    async with asyncio.timeout(5), client.stream("GET", "/events", headers=headers) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        async for line in response.aiter_lines():
            if line.startswith("id: "):
                ids.append(int(line[4:]))
            if line.startswith("data: "):
                assert json.loads(line[6:])["id"] == ids[-1]
                if len(ids) == count:
                    break
    return ids


ROUTES = [
    ("GET", "/jobs"),
    ("POST", "/jobs"),
    ("GET", "/jobs/x"),
    ("POST", "/jobs/x/answer"),
    ("POST", "/jobs/x/approve"),
    ("POST", "/jobs/x/reject"),
    ("POST", "/jobs/x/stop"),
    ("GET", "/events"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_every_route_needs_the_owner_key(tmp_path: Path, method: str, path: str) -> None:
    async with running(tmp_path) as (client, engine):
        for sent in ("", "Bearer wrong", KEY, "Bearer caf\u00e9"):
            headers = {b"authorization": sent.encode("latin-1")}
            response = await client.request(method, path, headers=headers, json={"request": "x"})
            assert response.status_code == 401, sent
        assert not engine.jobs()


async def test_a_short_owner_key_is_refused(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "o.db", one_round())
    with pytest.raises(ValueError, match="owner key"):
        create_app(engine, "short")
    await engine.close()


async def test_a_job_from_request_to_approval(tmp_path: Path) -> None:
    async with running(tmp_path) as (client, _):
        created = await client.post("/jobs", json={"request": "find out"})
        assert created.status_code == 201
        job_id = created.json()["id"]
        await state_of(client, job_id, "question")
        assert [j["id"] for j in (await client.get("/jobs")).json()] == [job_id]
        answered = await client.post(f"/jobs/{job_id}/answer", json={"answer": "blue"})
        assert answered.status_code == 200
        await state_of(client, job_id, "waiting_for_you")
        first = (await client.post(f"/jobs/{job_id}/approve")).json()
        second = (await client.post(f"/jobs/{job_id}/approve")).json()
        assert (first["changed"], second["changed"]) == (True, False)
        assert second["job"]["state"] == "done"
        assert (await client.post(f"/jobs/{job_id}/reject")).json()["changed"] is False
        late = await client.post(f"/jobs/{job_id}/answer", json={"answer": "red"})
        assert late.status_code == 409


async def test_stop_and_reject(tmp_path: Path) -> None:
    async with running(tmp_path) as (client, _):
        job_id = (await client.post("/jobs", json={"request": "x"})).json()["id"]
        await state_of(client, job_id, "question")
        stopped = (await client.post(f"/jobs/{job_id}/stop")).json()
        assert (stopped["changed"], stopped["job"]["state"]) == (True, "stopped")
        assert (await client.post(f"/jobs/{job_id}/approve")).json()["changed"] is False

        job_id = (await client.post("/jobs", json={"request": "y"})).json()["id"]
        await state_of(client, job_id, "question")
        await client.post(f"/jobs/{job_id}/answer", json={"answer": "a"})
        await state_of(client, job_id, "waiting_for_you")
        rejected = (await client.post(f"/jobs/{job_id}/reject")).json()
        assert (rejected["changed"], rejected["job"]["state"]) == (True, "stopped")


async def test_unknown_jobs_and_bad_input(tmp_path: Path) -> None:
    async with running(tmp_path) as (client, _):
        assert (await client.get("/jobs/nope")).status_code == 404
        for action in ("approve", "reject", "stop"):
            assert (await client.post(f"/jobs/nope/{action}")).status_code == 404
        assert (await client.post("/jobs", json={"request": ""})).status_code == 422
        for bad in ("abc", "-1"):
            response = await client.get("/events", headers={"Last-Event-ID": bad})
            assert response.status_code == 400


async def test_a_client_that_reconnects_misses_nothing_and_sees_nothing_twice(
    tmp_path: Path,
) -> None:
    async with running(tmp_path) as (client, engine):
        job_id = (await client.post("/jobs", json={"request": "x"})).json()["id"]
        await state_of(client, job_id, "question")
        before = len(engine.events())
        first = await read_events(client, 3)
        rest = asyncio.create_task(read_events(client, before + 3 - 3, after=first[-1]))
        await client.post(f"/jobs/{job_id}/answer", json={"answer": "a"})
        await state_of(client, job_id, "waiting_for_you")
        seen = first + await rest
        seen += await read_events(client, len(engine.events()) - len(seen), after=seen[-1])
        assert seen == [event.id for event in engine.events()]


async def test_a_stream_left_open_receives_later_events(tmp_path: Path) -> None:
    async with running(tmp_path) as (client, engine):
        listener = asyncio.create_task(read_events(client, 4))
        await asyncio.sleep(0.05)
        assert not listener.done()
        await client.post("/jobs", json={"request": "x"})
        assert await listener == [1, 2, 3, 4]
        await until(lambda: len(engine.events()) >= 4)
