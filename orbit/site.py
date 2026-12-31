"""The front page, the panel and what they call. Safe to put on a public address.

The owner signs in once with the key, which is then held only in a cookie no script can read, so it
is never part of an address. Anybody else is a visitor: their own jobs and memory, one helper of
each kind, no settings, no approvals, and a few jobs a day.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from orbit.api import NewAnswer, NewSettings, change_settings
from orbit.brain.brain import Brain, BrainError
from orbit.brain.provider import ProviderError
from orbit.brain.settings import Who
from orbit.config import Limits
from orbit.engine import Engine
from orbit.look import MOST_PICTURE, MOST_QUESTION, PNG, look
from orbit.look import PREFIX as LOOKS
from orbit.memory.memory import Memory
from orbit.memory.record import Kind, MemoryDown
from orbit.models import Event
from orbit.states import FINISHED_JOBS, JobState
from orbit.store import UnknownJob
from orbit.view import replay, view
from orbit.voice import MOST_AUDIO, MOST_SPOKEN, Voice, VoiceError

STATIC = Path(__file__).parent / "static"
REPLAY = Path(__file__).parent / "replay.json"
COOKIE = "orbit_session"
OWNER_SECONDS = 30 * 24 * 3600
VISITOR_SECONDS = 400 * 24 * 3600
# Sent by the pages with anything that changes something. Another site cannot send it for you.
PAGE_HEADER = "x-orbit"
SHOWN_JOBS = 8
KEEPALIVE_SECONDS = 10
RESTING = FINISHED_JOBS | {JobState.WAITING_FOR_YOU}
SAFE_HEADERS = [
    (
        b"content-security-policy",
        b"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        b"media-src 'self' blob:; "
        b"frame-ancestors 'self'; base-uri 'none'; form-action 'self'",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
]

# The front page alone may also show the film, from the YouTube address that sets no cookies.
FRONT_HEADERS = [
    (
        SAFE_HEADERS[0][0],
        SAFE_HEADERS[0][1] + b"; frame-src 'self' https://www.youtube-nocookie.com",
    ),
    *SAFE_HEADERS[1:],
]

# The simulated desktop: one page with its own script and fonts inside it, shown as it was made.
DEMO = Path(__file__).parent.parent / "design" / "orbit-demo.html"


def demo_headers() -> list[tuple[bytes, bytes]]:
    """Looser only where the demo needs it: its one script, by its hash, and its inline fonts.
    It may still reach nothing."""
    page = DEMO.read_text(encoding="utf-8") if DEMO.is_file() else ""
    hashes = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"
        for script in re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
    )
    policy = (
        f"default-src 'none'; script-src {hashes or "'none'"}; style-src 'unsafe-inline'; "
        "font-src data:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    )
    return [(b"content-security-policy", policy.encode()), *SAFE_HEADERS[1:]]


log = logging.getLogger("orbit")


class NewRequest(BaseModel):
    request: str = Field(min_length=1, max_length=8000)


class Login(BaseModel):
    key: str = Field(min_length=1, max_length=200)


class Auto(BaseModel):
    always_all: bool


@dataclass(frozen=True)
class Caller:
    owner: bool
    # Empty only for the owner.
    visitor: str
    # Where the call came from, hashed, for the limits.
    origin: str


@dataclass(frozen=True)
class SiteOptions:
    # Without this, only the owner can use it.
    visitors: bool = False
    # True behind the Sprite's address: cookies need HTTPS, and the caller is in a header.
    public: bool = False


def address(scope: Scope, public: bool) -> str:
    if public:
        headers = dict(scope["headers"])
        if found := headers.get(b"fly-client-ip"):
            return found.decode("latin-1")
        if found := headers.get(b"x-forwarded-for"):
            # The last one was added by the proxy in front of us; the rest could be made up.
            return found.decode("latin-1").split(",")[-1].strip()
    client = scope.get("client")
    return str(client[0]) if client else ""


class Guard:
    """Too many calls or too large a body are turned away, and every reply gets safety headers."""

    def __init__(self, app: ASGIApp, limits: Limits, public: bool) -> None:
        self.app = app
        self.limits = limits.web
        self.public = public
        self._seen: dict[str, deque[float]] = {}
        self.demo = demo_headers()

    def too_many(self, key: str, most: int) -> bool:
        now = time.monotonic()
        if len(self._seen) > 5000:
            self._seen = {k: v for k, v in self._seen.items() if v and now - v[-1] < 60}
        seen = self._seen.setdefault(key, deque())
        while seen and now - seen[0] >= 60:
            seen.popleft()
        if len(seen) >= most:
            return True
        seen.append(now)
        return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def safely(message: Message) -> None:
            if message["type"] == "http.response.start":
                own = {"/demo": self.demo, "/": FRONT_HEADERS}
                added = own.get(scope["path"], SAFE_HEADERS)
                message["headers"] = [*message.get("headers", []), *added]
            await send(message)

        path: str = scope["path"]
        caller = address(scope, self.public)
        if not path.startswith("/static/"):
            busy = self.too_many(caller, self.limits.requests_per_minute)
            if path == "/api/login":
                busy |= self.too_many(f"login {caller}", self.limits.logins_per_minute)
            if busy:
                said = {"detail": "Too many requests. Wait a minute and try again."}
                await JSONResponse(said, 429, {"Retry-After": "60"})(scope, receive, safely)
                return
        # The body is read here, so that one sent without its length is measured too.
        body = b""
        more = scope["method"] in ("POST", "PUT", "PATCH", "DELETE")
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            # A recording is larger than anything typed.
            larger = {"/api/listen": MOST_AUDIO, "/api/look": MOST_PICTURE * 4 // 3 + 8000}
            if len(body) > larger.get(path, self.limits.body_bytes):
                await JSONResponse({"detail": "That is too long."}, 413)(scope, receive, safely)
                return
        sent = False

        async def again() -> Message:
            nonlocal sent
            if sent or scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, again, safely)


class Sessions:
    """Signed cookies. The owner key signs them and is never put in one."""

    def __init__(self, key: str) -> None:
        self._key = key.encode()

    def _signed(self, text: str) -> str:
        mark = hmac.new(self._key, text.encode(), hashlib.sha256).hexdigest()
        return f"{text}.{mark}"

    def _read(self, cookie: str) -> list[str]:
        text, _, _ = cookie.rpartition(".")
        if not text or not hmac.compare_digest(self._signed(text).encode(), cookie.encode()):
            return []
        return text.split(".")

    def owner(self) -> str:
        return self._signed(f"owner.{int(time.time()) + OWNER_SECONDS}")

    def visitor(self, name: str) -> str:
        return self._signed(f"visitor.{name}")

    def read(self, cookie: str) -> tuple[bool, str]:
        """Is it the owner, and if not which visitor. Both empty for a cookie we did not make."""
        match self._read(cookie):
            case ["owner", until] if until.isdigit() and int(until) > time.time():
                return True, ""
            case ["visitor", name]:
                return False, name
            case _:
                return False, ""


MOST_SHOWN = 30
# How long "this one" still means what was last circled.
REMEMBERED = 300


class Look(BaseModel):
    # Base64 of a PNG, or empty when only words were said.
    picture: str = ""
    question: str = ""


class Spoken(BaseModel):
    text: str = Field(min_length=1)


def add_site(
    app: FastAPI,
    engine: Engine,
    owner_key: str,
    limits: Limits,
    brain: Brain | None = None,
    memory: Memory | None = None,
    options: SiteOptions | None = None,
    voice: Voice | None = None,
) -> None:
    options = options or SiteOptions()
    sessions = Sessions(owner_key)
    # The open streams of each address, oldest first.
    streams: dict[str, list[object]] = {}
    expected = f"Bearer {owner_key}".encode()
    api = APIRouter(prefix="/api")

    def remember(response: Response, value: str, seconds: int) -> None:
        response.set_cookie(
            COOKIE, value, max_age=seconds, httponly=True, secure=options.public, samesite="strict"
        )

    async def caller(request: Request, response: Response) -> Caller:
        origin = address(request.scope, options.public)
        origin = hashlib.sha256(f"{owner_key}{origin}".encode()).hexdigest()[:16]
        if request.method != "GET" and request.headers.get(PAGE_HEADER) != "1":
            raise HTTPException(403, "Open the page and try again.")
        sent = request.headers.get("authorization", "").encode("latin-1")
        if hmac.compare_digest(sent, expected):
            return Caller(True, "", origin)
        owner, visitor = sessions.read(request.cookies.get(COOKIE, ""))
        if owner:
            return Caller(True, "", origin)
        if not options.visitors:
            if request.url.path in ("/api/me", "/api/login"):
                return Caller(False, "nobody", origin)
            raise HTTPException(401, "Sign in first.")
        if not visitor:
            visitor = secrets.token_hex(12)
            remember(response, sessions.visitor(visitor), VISITOR_SECONDS)
        return Caller(False, visitor, origin)

    async def owner_only(who: Annotated[Caller, Depends(caller)]) -> Caller:
        if not who.owner:
            raise HTTPException(403, "Only the owner can do that.")
        return who

    def shown(job_id: str, who: Caller) -> dict[str, Any]:
        return view(engine.job_events(job_id), public=not who.owner)

    def mine(job_id: str, who: Caller) -> None:
        # Somebody else's job looks exactly like no job.
        if engine.whose(job_id) != who.visitor:
            raise HTTPException(404, "No such job.")

    def left(who: Caller) -> int:
        each = limits.visitors
        used = (
            (each.jobs_per_day_each, engine.visits_today(visitor=who.visitor)),
            (each.jobs_per_day_per_address, engine.visits_today(origin=who.origin)),
            (each.jobs_per_day_total, engine.visits_today()),
        )
        return max(0, min(most - done for most, done in used))

    def me_of(who: Caller) -> dict[str, Any]:
        said: dict[str, Any] = {"owner": who.owner, "visitors": options.visitors}
        said["replay"] = REPLAY.is_file()
        said["voice"] = who.owner and voice is not None
        if not who.owner and options.visitors:
            said["left_today"] = left(who)
            said["per_day"] = limits.visitors.jobs_per_day_each
        return said

    @api.get("/me")
    async def me(who: Annotated[Caller, Depends(caller)]) -> dict[str, Any]:
        return me_of(who)

    @api.post("/login")
    async def login(
        new: Login, who: Annotated[Caller, Depends(caller)], response: Response
    ) -> dict[str, Any]:
        if not hmac.compare_digest(new.key.strip().encode(), owner_key.encode()):
            raise HTTPException(401, "That is not the owner key.")
        remember(response, sessions.owner(), OWNER_SECONDS)
        return me_of(Caller(True, "", who.origin))

    @api.post("/logout")
    async def logout(
        who: Annotated[Caller, Depends(caller)], response: Response
    ) -> dict[str, bool]:
        response.delete_cookie(COOKIE)
        return {"owner": False}

    # Jobs

    def recent(who: Caller) -> list[dict[str, Any]]:
        return [shown(job.id, who) for job in engine.jobs_of(who.visitor)[:SHOWN_JOBS]]

    @api.get("/jobs")
    async def jobs(who: Annotated[Caller, Depends(caller)]) -> list[dict[str, Any]]:
        return recent(who)

    @api.get("/jobs/{job_id}")
    async def job(job_id: str, who: Annotated[Caller, Depends(caller)]) -> dict[str, Any]:
        mine(job_id, who)
        return shown(job_id, who)

    def turned_away(text: str, who: Caller) -> JSONResponse:
        said = {"detail": text, "replay": REPLAY.is_file()}
        response = JSONResponse(said, 429)
        remember(response, sessions.visitor(who.visitor), VISITOR_SECONDS)
        return response

    @api.post("/jobs", response_model=None)
    async def create(
        new: NewRequest, who: Annotated[Caller, Depends(caller)]
    ) -> dict[str, Any] | JSONResponse:
        text = new.request.strip()
        if not text:
            raise HTTPException(422, "Write what you want done.")
        if not who.owner:
            each = limits.visitors
            if len(text) > each.request_characters:
                raise HTTPException(413, f"Keep it under {each.request_characters} characters.")
            open_ = [j for j in engine.jobs_of(who.visitor) if j.state not in RESTING]
            if len(open_) >= each.at_once_each:
                return turned_away(
                    "You already have a job running. Wait for it, or press Stop.", who
                )
            if engine.visits_today(visitor=who.visitor) >= each.jobs_per_day_each:
                return turned_away(
                    f"You have used your {each.jobs_per_day_each} jobs for today.", who
                )
            if left(who) <= 0:
                return turned_away("Today's jobs for visitors are all used up.", who)
        # Nothing is awaited between the counting above and this, so two calls cannot both pass.
        created = engine.submit(text, who.visitor, who.origin if who.visitor else "")
        return shown(created.id, who)

    @api.post("/jobs/{job_id}/answer")
    async def answer(
        job_id: str, new: NewAnswer, who: Annotated[Caller, Depends(caller)]
    ) -> dict[str, Any]:
        mine(job_id, who)
        if not who.owner and len(new.answer) > limits.visitors.request_characters:
            raise HTTPException(413, "That answer is too long.")
        engine.answer(job_id, new.answer, new.task_id)
        return shown(job_id, who)

    @api.post("/jobs/{job_id}/stop")
    async def stop(job_id: str, who: Annotated[Caller, Depends(caller)]) -> dict[str, Any]:
        mine(job_id, who)
        await engine.stop(job_id)
        return shown(job_id, who)

    @api.post("/jobs/{job_id}/approve")
    async def approve(job_id: str, who: Annotated[Caller, Depends(owner_only)]) -> dict[str, Any]:
        mine(job_id, who)
        await engine.yes(job_id)
        return shown(job_id, who)

    @api.post("/jobs/{job_id}/reject")
    async def reject(job_id: str, who: Annotated[Caller, Depends(owner_only)]) -> dict[str, Any]:
        mine(job_id, who)
        engine.reject(job_id)
        return shown(job_id, who)

    # What changes

    async def changes(who: Caller, after: int, mine_: object) -> AsyncIterator[str]:
        """Every job of this caller's, then each one again whenever what it shows changes."""
        sent: dict[str, str] = {}

        def news(job: dict[str, Any]) -> str:
            # The number moves with every event, whether or not anything shown did.
            said = json.dumps({k: v for k, v in job.items() if k != "seq"})
            if sent.get(job["id"]) == said:
                return ""
            sent[job["id"]] = said
            return f"data: {json.dumps(job)}\n\n"

        try:
            for job in reversed(recent(who)):
                yield news(job)
            yield "event: ready\ndata: {}\n\n"
            async for event in engine.follow(after, KEEPALIVE_SECONDS):
                if mine_ not in streams.get(who.origin, ()):
                    return
                if event is None:
                    yield ": still here\n\n"
                elif event.job_id.startswith(LOOKS):
                    continue
                elif engine.whose(event.job_id) == who.visitor and (
                    said := news(shown(event.job_id, who))
                ):
                    yield said
        finally:
            if mine_ in (held := streams.get(who.origin, [])):
                held.remove(mine_)

    @api.get("/feed")
    async def feed(who: Annotated[Caller, Depends(caller)]) -> StreamingResponse:
        # A closed page is only noticed when something is next sent to it, so rather than turn a
        # reload away, the oldest stream of this address is ended.
        held = streams.setdefault(who.origin, [])
        del held[: max(0, len(held) + 1 - limits.web.streams_per_address)]
        this = object()
        held.append(this)
        response = StreamingResponse(
            changes(who, engine.last_event(), this),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        if who.visitor:
            remember(response, sessions.visitor(who.visitor), VISITOR_SECONDS)
        return response

    # The team

    async def team_of(who: Caller) -> dict[str, Any]:
        if brain is None:
            return {"roles": {}, "models": [], "always_all": False}
        roles: dict[str, Any] = {}
        for role in Who:
            found = brain.settings(role)
            roles[role] = {
                "count": found.count if who.owner else 1,
                "model": found.model,
                "effort": found.effort,
            }
        models = [{"name": m.name, "levels": m.levels} for m in await brain.models() if m.usable]
        return {"roles": roles, "models": models, "always_all": who.owner and brain.always_all()}

    @api.get("/team")
    async def team(who: Annotated[Caller, Depends(caller)]) -> dict[str, Any]:
        return await team_of(who)

    @api.put("/team/{role}")
    async def change(
        role: Who, new: NewSettings, who: Annotated[Caller, Depends(owner_only)]
    ) -> dict[str, Any]:
        if brain is None:
            raise HTTPException(404, "There is no team here.")
        await change_settings(brain, role, new)
        return await team_of(who)

    @api.put("/auto")
    async def auto(new: Auto, who: Annotated[Caller, Depends(owner_only)]) -> dict[str, Any]:
        if brain is None:
            raise HTTPException(404, "There is no team here.")
        brain.option("always_all", "1" if new.always_all else "0")
        return await team_of(who)

    # What is remembered. Everybody reads their own; only the owner deletes.

    @api.get("/memory")
    async def remembered(who: Annotated[Caller, Depends(caller)]) -> dict[str, Any]:
        if memory is None:
            return {"off": True, "items": []}
        own = memory if who.owner else memory.visitor(who.visitor)
        try:
            items: list[dict[str, str]] = []
            for kind in (Kind.LESSONS, Kind.TOOLS, Kind.LIKES):
                current = [r for r in await own.every(kind) if r.replaced_by is None]
                for record in current[: MOST_SHOWN if who.owner else 5]:
                    item = {"kind": str(kind), "text": record.text}
                    if who.owner:
                        item |= {"id": record.id, "job": asked_for(record.job_id)}
                        item["file"] = record.about
                    items.append(item)
        except MemoryDown:
            return {"off": True, "items": []}
        return {"off": False, "items": items}

    def asked_for(job_id: str) -> str:
        """The request a memory came from, if this Orbit still has that job."""
        try:
            return engine.job(job_id).request[:120]
        except UnknownJob:
            return ""

    @api.delete("/memory/{kind}/{record_id}")
    async def forget(
        kind: Kind, record_id: str, who: Annotated[Caller, Depends(owner_only)]
    ) -> dict[str, bool]:
        if memory is None:
            raise HTTPException(404, "There is no memory here.")
        try:
            await memory.forget(kind, record_id)
        except MemoryDown:
            raise HTTPException(503, "Memory cannot be reached.") from None
        return {"deleted": True}

    # Voice is the owner's. The words come back to be read and sent by hand, so speaking alone
    # never starts a job or agrees to anything.

    @api.post("/listen")
    async def listen(
        request: Request, who: Annotated[Caller, Depends(owner_only)]
    ) -> dict[str, str]:
        if voice is None:
            raise HTTPException(404, "There is no voice here.")
        kind = request.headers.get("content-type", "")
        audio = await request.body()
        if not kind.startswith("audio/") or not audio:
            raise HTTPException(400, "That was not a recording.")
        try:
            return {"words": await voice.hear(audio, kind)}
        except VoiceError as error:
            log.warning("listening failed: %s", error)
            raise HTTPException(502, "I could not make out the recording.") from None

    @api.post("/speak")
    async def speak(new: Spoken, who: Annotated[Caller, Depends(owner_only)]) -> Response:
        if voice is None:
            raise HTTPException(404, "There is no voice here.")
        try:
            audio = await voice.speak(new.text[:MOST_SPOKEN])
        except VoiceError as error:
            log.warning("speaking failed: %s", error)
            raise HTTPException(502, "I could not read that aloud.") from None
        return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})

    # What the owner said to the Windows app, with anything they circled.
    # The last exchange is remembered for a few minutes, for "and this one?".
    last: list[tuple[float, str]] = []

    @api.post("/look")
    async def screen(new: Look, who: Annotated[Caller, Depends(owner_only)]) -> dict[str, str]:
        if brain is None:
            raise HTTPException(404, "There is no team here.")
        try:
            picture = base64.b64decode(new.picture, validate=True)
        except ValueError:
            picture = b""
        sent = bool(new.picture)
        if sent and (not picture.startswith(PNG) or len(picture) > MOST_PICTURE):
            raise HTTPException(400, "That was not a picture I can read.")
        words = new.question.strip()[:MOST_QUESTION]
        if not sent and not words:
            raise HTTPException(400, "I heard nothing.")
        now = time.monotonic()
        earlier = last[0][1] if last and now - last[0][0] < REMEMBERED else ""
        try:
            said = await look(
                brain, secrets.token_hex(8), picture if sent else None, words, earlier
            )
        except (BrainError, ProviderError) as error:
            log.warning("looking failed: %s", error)
            raise HTTPException(
                502, "I could not look at it. The free AI limit may be used up."
            ) from None
        seen = said.seen
        if not sent and earlier:
            seen = earlier
        record = f"Circled: {seen[:1500]}\nThey said: {words}\nYou answered: {said.answer[:500]}"
        last[:] = [(now, record)]
        if not said.job:
            engine.add_talk(words or "What is this?", said.answer)
        job = ""
        if said.job:
            job = engine.submit(words or "What is this?", given=seen or "Nothing was circled.").id
        return {"answer": said.answer, "job": job}

    @api.get("/history")
    async def history(who: Annotated[Caller, Depends(owner_only)]) -> list[dict[str, str]]:
        return engine.chats()

    # The recorded run. It asks no AI: it only reads the file.

    @api.get("/replay")
    async def recorded() -> dict[str, Any]:
        if not REPLAY.is_file():
            raise HTTPException(404, "No replay has been recorded.")
        found = json.loads(REPLAY.read_text(encoding="utf-8"))
        events = [Event.model_validate(event) for event in found["events"]]
        return {"recorded": found["recorded"], **replay(events)}

    app.include_router(api)

    @app.exception_handler(RequestValidationError)
    async def unclear(request: Request, error: RequestValidationError) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "That was not understood."}, 422)
        return await request_validation_exception_handler(request, error)

    @app.get("/")
    async def front() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/demo")
    async def demo() -> FileResponse:
        return FileResponse(DEMO, media_type="text/html")

    @app.get("/panel")
    async def panel() -> FileResponse:
        return FileResponse(STATIC / "panel.html")

    if STATIC.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.add_middleware(Guard, limits=limits, public=options.public)


async def keep_awake_while_working(engine: Engine, seconds: float = 30) -> None:
    """A Sprite with no open connection sleeps, which would freeze a job half done."""
    held = False
    while True:
        busy = any(
            job.state not in RESTING and job.state != JobState.QUESTION for job in engine.jobs()
        )
        if busy or held:
            try:
                what = ["--for", "3m"] if busy else ["--release"]
                process = await asyncio.create_subprocess_exec(
                    "sprite-env",
                    "keep-awake",
                    *what,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await process.wait()
                held = busy
            except OSError as error:
                log.warning("could not keep this Sprite awake: %s", error)
        await asyncio.sleep(seconds)
