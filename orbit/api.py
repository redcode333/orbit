"""The HTTP API for the owner. Every route here needs the owner key.

The web pages and what visitors may call are in `orbit.site`.
"""

import hmac
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from orbit.brain.brain import Brain, ModelInfo
from orbit.brain.settings import MOST_OF_A_KIND, RoleSettings, Who
from orbit.engine import Engine
from orbit.memory.memory import Memory, Recall, SecretRefused
from orbit.memory.record import Kind, MemoryDown, Record
from orbit.models import JobView
from orbit.store import NotWaiting, UnknownJob

SHORTEST_KEY = 16


class NewJob(BaseModel):
    request: str = Field(min_length=1, max_length=8000)


class NewAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=8000)
    task_id: str | None = None


class NewSettings(BaseModel):
    """Anything left out stays as it is."""

    model: str | None = Field(default=None, min_length=1, max_length=100)
    effort: str | None = None
    tries: int | None = Field(default=None, ge=1, le=6)
    count: int | None = Field(default=None, ge=1, le=MOST_OF_A_KIND)


class Options(BaseModel):
    always_all: bool = False
    daily_usd: float = Field(default=2.0, ge=0, le=1000)


class NewText(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class Changed(BaseModel):
    changed: bool
    job: JobView


def create_app(
    engine: Engine, owner_key: str, brain: Brain | None = None, memory: Memory | None = None
) -> FastAPI:
    if len(owner_key) < SHORTEST_KEY:
        raise ValueError(f"the owner key must be at least {SHORTEST_KEY} characters")
    expected = f"Bearer {owner_key}".encode()

    async def owner(authorization: Annotated[str, Header()] = "") -> None:
        # Compared as bytes: comparing text raises on characters outside ASCII.
        if not hmac.compare_digest(authorization.encode("latin-1"), expected):
            raise HTTPException(401, "missing or wrong owner key")

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    routes = APIRouter(dependencies=[Depends(owner)])

    @app.exception_handler(UnknownJob)
    async def unknown(request: Request, error: UnknownJob) -> JSONResponse:
        return JSONResponse({"detail": "no such job"}, 404)

    @app.exception_handler(NotWaiting)
    async def not_waiting(request: Request, error: NotWaiting) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    # Every route is async so that it runs on the event loop, where the database is used.

    @routes.post("/jobs", status_code=201)
    async def create(new: NewJob) -> JobView:
        return engine.submit(new.request)

    @routes.get("/jobs")
    async def every_job() -> list[JobView]:
        return engine.jobs()

    @routes.get("/jobs/{job_id}")
    async def one_job(job_id: str) -> JobView:
        return engine.job(job_id)

    @routes.post("/jobs/{job_id}/answer")
    async def answer(job_id: str, new: NewAnswer) -> JobView:
        engine.answer(job_id, new.answer, new.task_id)
        return engine.job(job_id)

    @routes.post("/jobs/{job_id}/approve")
    async def approve(job_id: str) -> Changed:
        return Changed(changed=await engine.yes(job_id), job=engine.job(job_id))

    @routes.post("/jobs/{job_id}/reject")
    async def reject(job_id: str) -> Changed:
        return Changed(changed=engine.reject(job_id), job=engine.job(job_id))

    @routes.post("/jobs/{job_id}/stop")
    async def stop(job_id: str) -> Changed:
        return Changed(changed=await engine.stop(job_id), job=engine.job(job_id))

    @routes.get("/events")
    async def events(last_event_id: Annotated[str, Header()] = "0") -> StreamingResponse:
        if not (last_event_id.isascii() and last_event_id.isdigit()):
            raise HTTPException(400, "Last-Event-ID must be a whole number")
        return StreamingResponse(
            _stream(engine, int(last_event_id)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    if brain:
        _brain_routes(routes, brain)
    if memory:
        _memory_routes(app, routes, memory)
    app.include_router(routes)
    return app


async def change_settings(brain: Brain, who: Who, new: NewSettings) -> None:
    old = brain.settings(who)
    model = new.model or old.model
    usable = {m.name: m for m in await brain.models() if m.usable}
    if new.model and (model not in usable or not brain.provider.catalog.find(model)):
        raise HTTPException(409, "that model cannot be used right now")
    levels = usable[model].levels if model in usable else ()
    effort = new.effort or brain.provider.catalog.level(model, old.effort)
    if levels and effort not in levels:
        raise HTTPException(422, f"{model} accepts only {', '.join(levels)}")
    brain.save(who, model, effort, new.tries or old.tries)
    if new.count:
        if who == Who.ORBIT and new.count != 1:
            raise HTTPException(422, "there is always exactly one Orbit")
        brain.option(f"count:{who}", str(new.count))


def _brain_routes(routes: APIRouter, brain: Brain) -> None:
    def current() -> dict[Who, RoleSettings]:
        return {who: brain.settings(who) for who in Who}

    @routes.get("/settings")
    async def settings() -> dict[Who, RoleSettings]:
        return current()

    @routes.put("/settings/{who}")
    async def change(who: Who, new: NewSettings) -> dict[Who, RoleSettings]:
        await change_settings(brain, who, new)
        return current()

    @routes.get("/options")
    async def options() -> Options:
        return Options(always_all=brain.always_all(), daily_usd=brain.daily_limit())

    @routes.put("/options")
    async def change_options(new: Options) -> Options:
        brain.option("always_all", "1" if new.always_all else "0")
        brain.option("daily_limit", str(new.daily_usd))
        return await options()

    @routes.get("/models")
    async def models() -> list[ModelInfo]:
        return await brain.models()


def _memory_routes(app: FastAPI, routes: APIRouter, memory: Memory) -> None:
    @app.exception_handler(MemoryDown)
    async def down(request: Request, error: MemoryDown) -> JSONResponse:
        return JSONResponse({"detail": "memory is off: it cannot be reached"}, 503)

    @app.exception_handler(SecretRefused)
    async def secret(request: Request, error: SecretRefused) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 422)

    # Before the route for one kind, which would otherwise take "search" as a kind.
    @routes.get("/memory/search")
    async def search(q: str) -> Recall:
        return await memory.recall(q, tuple(Kind))

    @routes.get("/memory/{kind}")
    async def every(kind: Kind) -> list[Record]:
        return await memory.every(kind)

    @routes.put("/memory/{kind}/{record_id}")
    async def correct(kind: Kind, record_id: str, new: NewText) -> Record:
        try:
            return await memory.correct(kind, record_id, new.text)
        except KeyError:
            raise HTTPException(404, "no such memory") from None

    @routes.delete("/memory/{kind}/{record_id}", status_code=204)
    async def forget(kind: Kind, record_id: str) -> None:
        await memory.forget(kind, record_id)


async def _stream(engine: Engine, after: int) -> AsyncIterator[str]:
    async for event in engine.follow(after):
        if event is None:
            yield ": still here\n\n"
        else:
            yield f"id: {event.id}\ndata: {event.model_dump_json()}\n\n"
