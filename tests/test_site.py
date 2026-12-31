"""What a public address lets through: visitors apart from the owner and from each other."""

import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

from orbit.api import create_app
from orbit.config import Limits, VisitorLimits, WebLimits
from orbit.engine import Engine
from orbit.interfaces import Tools
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.memory.record import Kind, Record
from orbit.memory.scoped import ScopedMemory
from orbit.models import Done, Failed, Finding, Outcome, Question, Task
from orbit.site import SiteOptions, add_site
from orbit.visitor import VISITOR

from .scripted import make_engine, one_round, spec, until
from .server import serving

KEY = "test-owner-key-0123456789"
PAGE = {"X-Orbit": "1"}


async def asks_once(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
    if not task.answers:
        return Question(text="Which?")
    return Done(result="done with it")


@asynccontextmanager
async def site(
    tmp_path: Path,
    limits: Limits | None = None,
    visitors: bool = True,
    script: object = asks_once,
) -> AsyncGenerator[tuple[str, Engine]]:
    engine = make_engine(tmp_path / "o.db", one_round(spec("a")), scout=script)  # pyright: ignore[reportArgumentType]
    app = create_app(engine, KEY)
    add_site(app, engine, KEY, limits or Limits(), options=SiteOptions(visitors=visitors))
    async with serving(app) as url:
        try:
            yield url, engine
        finally:
            await engine.close()


def person(url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=url, headers=PAGE, timeout=5)


@asynccontextmanager
async def owner(url: str) -> AsyncGenerator[httpx.AsyncClient]:
    async with person(url) as client:
        assert (await client.post("/api/login", json={"key": KEY})).status_code == 200
        yield client


async def state_of(client: httpx.AsyncClient, job_id: str, wanted: str) -> None:
    async with asyncio.timeout(5):
        while (await client.get(f"/api/jobs/{job_id}")).json()["state"] != wanted:  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def test_nobody_sees_anybody_elses_job(tmp_path: Path) -> None:
    async with (
        site(tmp_path) as (url, _),
        owner(url) as boss,
        person(url) as first,
        person(url) as second,
    ):
        mine = (await boss.post("/api/jobs", json={"request": "my private thing"})).json()
        theirs = (await first.post("/api/jobs", json={"request": "a visitor's"})).json()
        assert [j["id"] for j in (await first.get("/api/jobs")).json()] == [theirs["id"]]
        assert (await second.get("/api/jobs")).json() == []
        assert [j["id"] for j in (await boss.get("/api/jobs")).json()] == [mine["id"]]
        for client, job_id in ((first, mine["id"]), (second, theirs["id"])):
            assert (await client.get(f"/api/jobs/{job_id}")).status_code == 404
            for what in ("stop", "answer"):
                sent = await client.post(f"/api/jobs/{job_id}/{what}", json={"answer": "x"})
                assert sent.status_code == 404


async def test_the_owners_cookie_holds_no_key_and_is_needed_for_changes(tmp_path: Path) -> None:
    async with site(tmp_path) as (url, _):
        async with person(url) as visitor:
            assert (await visitor.post("/api/login", json={"key": "wrong" * 5})).status_code == 401
            for method, path in (
                ("PUT", "/api/team/builder"),
                ("PUT", "/api/auto"),
                ("POST", "/api/jobs/x/approve"),
                ("POST", "/api/jobs/x/reject"),
            ):
                body = {"count": 3, "always_all": True}
                assert (await visitor.request(method, path, json=body)).status_code == 403
            # The owner API beside it still wants the key itself.
            assert (await visitor.get("/jobs")).status_code == 401
            assert (await visitor.delete("/memory/lessons/x")).status_code in (401, 404)
        async with owner(url) as boss:
            assert KEY not in "".join(boss.cookies.values())
            assert (await boss.get("/api/me")).json()["owner"] is True
            forged = person(url)
            forged.cookies.set("orbit_session", "owner.9999999999.0000")
            async with forged:
                assert (await forged.get("/api/me")).json()["owner"] is False


async def test_a_change_from_another_site_is_refused(tmp_path: Path) -> None:
    async with site(tmp_path) as (url, engine), httpx.AsyncClient(base_url=url) as other:
        assert (await other.post("/api/jobs", json={"request": "x"})).status_code == 403
        assert not engine.jobs()


async def test_without_visitors_only_the_owner_gets_in(tmp_path: Path) -> None:
    async with site(tmp_path, visitors=False) as (url, engine), person(url) as stranger:
        assert (await stranger.get("/api/me")).json()["owner"] is False
        assert (await stranger.get("/api/jobs")).status_code == 401
        assert (await stranger.post("/api/jobs", json={"request": "x"})).status_code == 401
        assert not engine.jobs()


async def test_one_at_a_time_and_three_a_day(tmp_path: Path) -> None:
    async with site(tmp_path) as (url, engine), person(url) as visitor:
        job = (await visitor.post("/api/jobs", json={"request": "1"})).json()
        busy = await visitor.post("/api/jobs", json={"request": "2"})
        assert busy.status_code == 429 and "already" in busy.json()["detail"]
        for number in ("2", "3"):
            await visitor.post(f"/api/jobs/{job['id']}/stop")
            job = (await visitor.post("/api/jobs", json={"request": number})).json()
        await visitor.post(f"/api/jobs/{job['id']}/stop")
        over = await visitor.post("/api/jobs", json={"request": "4"})
        assert over.status_code == 429 and "3 jobs" in over.json()["detail"]
        assert (await visitor.get("/api/me")).json()["left_today"] == 0
        assert len(engine.jobs()) == 3


async def test_the_day_has_a_total_and_a_new_cookie_does_not_reset_an_address(
    tmp_path: Path,
) -> None:
    limits = Limits(visitors=VisitorLimits(jobs_per_day_total=2, jobs_per_day_per_address=2))
    async with site(tmp_path, limits) as (url, engine):
        for number in range(2):
            async with person(url) as visitor:
                assert (await visitor.post("/api/jobs", json={"request": str(number)})).is_success
        async with person(url) as third:
            assert (await third.post("/api/jobs", json={"request": "x"})).status_code == 429
        async with owner(url) as boss:
            assert (await boss.post("/api/jobs", json={"request": "owner"})).is_success
        assert len(engine.jobs()) == 3


async def test_long_requests_and_fast_callers_are_turned_away(tmp_path: Path) -> None:
    limits = Limits(web=WebLimits(body_bytes=3000, requests_per_minute=8))
    async with site(tmp_path, limits) as (url, engine), person(url) as visitor:
        assert (await visitor.post("/api/jobs", json={"request": "a" * 2500})).status_code == 413
        assert (await visitor.post("/api/jobs", json={"request": "a" * 5000})).status_code == 413
        assert not engine.jobs()
        codes = [(await visitor.get("/api/me")).status_code for _ in range(8)]
        assert codes[-1] == 429


async def test_a_visitor_is_told_nothing_about_the_machinery(tmp_path: Path) -> None:
    secret = "RuntimeError: /home/sprite/orbit/x.py via http://sprite.internal/v1/gateway"

    async def breaks(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        return Failed(why=secret)

    async with site(tmp_path, script=breaks) as (url, _), person(url) as visitor:
        job = (await visitor.post("/api/jobs", json={"request": "x"})).json()
        await state_of(visitor, job["id"], "waiting_for_you")
        said = (await visitor.get(f"/api/jobs/{job['id']}")).text
        assert "sprite" not in said.lower().replace("sealed", "") and "/home/" not in said


async def test_the_feed_sends_only_the_callers_jobs(tmp_path: Path) -> None:
    async with site(tmp_path) as (url, _), owner(url) as boss, person(url) as visitor:
        await boss.post("/api/jobs", json={"request": "owner's secret"})
        mine = (await visitor.post("/api/jobs", json={"request": "mine"})).json()
        seen: list[str] = []
        async with asyncio.timeout(5), visitor.stream("GET", "/api/feed") as response:
            async for line in response.aiter_lines():
                if line.startswith('data: {"'):
                    seen.append(json.loads(line[6:])["id"])
                if line == "event: ready":
                    break
        assert seen == [mine["id"]]


async def test_each_visitor_has_a_memory_of_their_own() -> None:
    owners = Memory(LocalMemory(), "abc123")
    scoped = ScopedMemory(owners)

    def record(text: str) -> Record:
        return Record.new(text=text, kind=Kind.LIKES, job_id="j", source="t", proven=False)

    await scoped.save(record("owner likes blue"))
    VISITOR.set("aaaa")
    await scoped.save(record("visitor likes red"))
    assert [r.text for r in await scoped.every(Kind.LIKES)] == ["visitor likes red"]
    assert [r.text for r in (await scoped.recall("likes", (Kind.LIKES,))).records] == [
        "visitor likes red"
    ]
    VISITOR.set("bbbb")
    assert await scoped.every(Kind.LIKES) == []
    assert (await scoped.recall("likes", (Kind.LIKES,))).records == ()
    VISITOR.set("")
    assert [r.text for r in await owners.every(Kind.LIKES)] == ["owner likes blue"]


async def test_a_visitors_job_runs_as_that_visitor(tmp_path: Path) -> None:
    seen: list[str] = []

    async def notes_who(task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        seen.append(VISITOR.get())
        return Done(result="ok")

    engine = make_engine(tmp_path / "o.db", one_round(spec("a")), scout=notes_who)
    engine.submit("x", "abcd", "origin")
    engine.submit("y")
    await until(lambda: len(seen) == 2)
    assert sorted(seen) == ["", "abcd"]
    assert VISITOR.get() == ""
    await engine.close()


async def test_only_the_owner_deletes_a_memory(tmp_path: Path) -> None:
    memory = Memory(LocalMemory(), "abc123")
    kept = Record.new(text="keep it short", kind=Kind.LIKES, job_id="j", source="t", proven=False)
    await memory.save(kept)
    engine = make_engine(tmp_path / "o.db", one_round(spec("a")), scout=asks_once)  # pyright: ignore[reportArgumentType]
    app = create_app(engine, KEY, memory=memory)
    add_site(app, engine, KEY, Limits(), memory=memory, options=SiteOptions(visitors=True))
    path = f"/api/memory/likes/{kept.id}"
    async with serving(app) as url:
        async with person(url) as visitor:
            assert (await visitor.delete(path)).status_code == 403
            assert "keep it short" not in (await visitor.get("/api/memory")).text
        async with owner(url) as boss:
            (item,) = (await boss.get("/api/memory")).json()["items"]
            assert (item["id"], item["text"]) == (kept.id, "keep it short")
            async with httpx.AsyncClient(base_url=url, cookies=boss.cookies) as other_site:
                assert (await other_site.delete(path)).status_code == 403
            assert (await boss.delete(path)).status_code == 200
            assert (await boss.get("/api/memory")).json()["items"] == []
    await engine.close()
