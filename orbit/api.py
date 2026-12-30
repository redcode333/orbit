"""The HTTP API. Every route needs the owner key."""

import hmac
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from orbit.engine import Engine
from orbit.models import JobView
from orbit.store import NotWaiting, UnknownJob

SHORTEST_KEY = 16


class NewJob(BaseModel):
    request: str = Field(min_length=1, max_length=8000)


class NewAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=8000)
    task_id: str | None = None


class Changed(BaseModel):
    changed: bool
    job: JobView


def create_app(engine: Engine, owner_key: str) -> FastAPI:
    if len(owner_key) < SHORTEST_KEY:
        raise ValueError(f"the owner key must be at least {SHORTEST_KEY} characters")
    expected = f"Bearer {owner_key}".encode()

    async def owner(authorization: Annotated[str, Header()] = "") -> None:
        # Compared as bytes: comparing text raises on characters outside ASCII.
        if not hmac.compare_digest(authorization.encode("latin-1"), expected):
            raise HTTPException(401, "missing or wrong owner key")

    app = FastAPI(dependencies=[Depends(owner)], docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(UnknownJob)
    async def unknown(request: Request, error: UnknownJob) -> JSONResponse:
        return JSONResponse({"detail": "no such job"}, 404)

    @app.exception_handler(NotWaiting)
    async def not_waiting(request: Request, error: NotWaiting) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    # Every route is async so that it runs on the event loop, where the database is used.

    @app.post("/jobs", status_code=201)
    async def create(new: NewJob) -> JobView:
        return engine.submit(new.request)

    @app.get("/jobs")
    async def every_job() -> list[JobView]:
        return engine.jobs()

    @app.get("/jobs/{job_id}")
    async def one_job(job_id: str) -> JobView:
        return engine.job(job_id)

    @app.post("/jobs/{job_id}/answer")
    async def answer(job_id: str, new: NewAnswer) -> JobView:
        engine.answer(job_id, new.answer, new.task_id)
        return engine.job(job_id)

    @app.post("/jobs/{job_id}/approve")
    async def approve(job_id: str) -> Changed:
        return Changed(changed=engine.approve(job_id), job=engine.job(job_id))

    @app.post("/jobs/{job_id}/reject")
    async def reject(job_id: str) -> Changed:
        return Changed(changed=engine.reject(job_id), job=engine.job(job_id))

    @app.post("/jobs/{job_id}/stop")
    async def stop(job_id: str) -> Changed:
        return Changed(changed=await engine.stop(job_id), job=engine.job(job_id))

    @app.get("/events")
    async def events(last_event_id: Annotated[str, Header()] = "0") -> StreamingResponse:
        if not (last_event_id.isascii() and last_event_id.isdigit()):
            raise HTTPException(400, "Last-Event-ID must be a whole number")
        return StreamingResponse(
            _stream(engine, int(last_event_id)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


async def _stream(engine: Engine, after: int) -> AsyncIterator[str]:
    async for event in engine.follow(after):
        if event is None:
            yield ": still here\n\n"
        else:
            yield f"id: {event.id}\ndata: {event.model_dump_json()}\n\n"
