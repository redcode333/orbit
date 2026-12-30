"""One queue for every model call: limits, retries, checked answers and a record of each."""

import asyncio
import random
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from orbit.brain.provider import Ask, Image, Provider, ProviderError, Raw, Source, TooBusy
from orbit.brain.settings import (
    COUNTS,
    DEFAULT_MODEL,
    FLASH,
    LITE,
    THINKING,
    TRIES,
    Effort,
    RoleSettings,
    Who,
)
from orbit.config import Limits, ModelLimits
from orbit.db import now
from orbit.models import Frozen
from orbit.store import Store

# Attempts on one model before moving to the lighter one.
ATTEMPTS = 3
# On the last there is nowhere else to go, so it is worth waiting longer.
LAST_ATTEMPTS = 6
MOST_WAIT = 90.0
# A call still running after this many seconds says so, so that the screen never looks stuck.
SLOW_AFTER = 10.0
# How long a model that was given up on is left alone.
REST_SECONDS = 120.0


class BrainError(Exception):
    pass


class BadAnswer(BrainError):
    pass


class Unavailable(BrainError):
    pass


class OutOfTokens(BrainError):
    pass


class Call(Frozen):
    job_id: str
    role: Who
    model: str
    switched_from: str | None
    input_tokens: int
    output_tokens: int
    seconds: float
    time: str


class ModelInfo(Frozen):
    name: str
    usable: bool
    why: str


class Reply[T](Frozen):
    value: T
    model: str
    sources: tuple[Source, ...] = ()


class _Line:
    """The queue for one model: so many at once, and so many in any minute."""

    def __init__(self, limits: ModelLimits) -> None:
        self.running = asyncio.Semaphore(limits.at_once)
        self.per_minute = limits.per_minute
        self.started: deque[float] = deque()

    def delay(self) -> float:
        """How long until another call may start. Zero means now, and takes the place."""
        now_ = time.monotonic()
        while self.started and now_ - self.started[0] >= 60:
            self.started.popleft()
        if len(self.started) < self.per_minute:
            self.started.append(now_)
            return 0
        return 60 - (now_ - self.started[0])


class Model:
    """The brain as one role working on one job."""

    def __init__(self, brain: "Brain", job_id: str, who: Who) -> None:
        self._brain = brain
        self.job_id = job_id
        self.who = who

    async def ask[T: BaseModel](
        self,
        prompt: str,
        shape: type[T],
        *,
        system: str = "",
        images: tuple[Image, ...] = (),
    ) -> Reply[T]:
        """An answer that fits `shape`, asked for once more if the first does not."""
        schema = shape.model_json_schema()
        asked = prompt
        for attempt in (1, 2):
            raw, model = await self._brain.send(self, system, asked, images, schema, False)
            try:
                value = shape.model_validate_json(raw.text)
            except ValidationError as error:
                if attempt == 2:
                    raise BadAnswer(f"{model} gave the wrong shape twice: {error}"[:500]) from None
                asked = (
                    f"{prompt}\n\nYour last answer could not be used: {str(error)[:800]}\n"
                    "Answer again with JSON that fits the schema."
                )
                continue
            return Reply[T](value=value, model=model, sources=raw.sources)
        raise AssertionError("unreachable")

    async def search(self, prompt: str, *, system: str = "") -> Reply[str]:
        """Text found by searching the web, with the links it came from."""
        raw, model = await self._brain.send(self, system, prompt, (), None, True)
        return Reply[str](value=raw.text, model=model, sources=raw.sources)


class Brain:
    def __init__(
        self,
        provider: Provider,
        limits: Limits,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.provider = provider
        self.limits = limits
        self._sleep = sleep
        self._lines: dict[str, _Line] = {}
        self._resting: dict[str, float] = {}
        self._store: Store | None = None

    def attach(self, store: Store) -> None:
        """The engine gives the brain the database, for settings, records and events."""
        self._store = store

    @property
    def store(self) -> Store:
        if self._store is None:
            raise BrainError("the brain has no database yet")
        return self._store

    def model(self, job_id: str, who: Who) -> Model:
        return Model(self, job_id, who)

    # Settings

    async def models(self) -> list[ModelInfo]:
        """Every model we know of, marked usable only if its connector answers and offers it."""
        known = [FLASH, LITE]
        try:
            offered = await self.provider.models()
        except ProviderError as error:
            return [ModelInfo(name=name, usable=False, why=str(error)[:200]) for name in known]
        return [
            ModelInfo(
                name=name, usable=name in offered, why="" if name in offered else "not offered"
            )
            for name in dict.fromkeys([*known, *offered])
        ]

    def settings(self, who: Who) -> RoleSettings:
        row = self.store.db.one("select model, effort from settings where role=?", who)
        if row is None:
            return RoleSettings(model=DEFAULT_MODEL[who], effort=Effort.CAREFUL)
        return RoleSettings(model=row["model"], effort=Effort(row["effort"]))

    def save(self, who: Who, model: str, effort: Effort) -> None:
        with self.store.db.change() as change:
            change.execute("insert or replace into settings values(?,?,?)", who, model, effort)

    def tries(self, who: Who) -> int:
        return TRIES[self.settings(who).effort]

    def count(self, who: Who) -> int:
        """The most helpers of this kind a job may use. Orbit is always one."""
        if who == Who.ORBIT:
            return 1
        row = self.store.db.one("select value from options where name=?", f"count:{who}")
        return int(row["value"]) if row else COUNTS[who]

    def always_all(self) -> bool:
        row = self.store.db.one("select value from options where name='always_all'")
        return bool(row and row["value"] == "1")

    def option(self, name: str, value: str) -> None:
        with self.store.db.change() as change:
            change.execute("insert or replace into options values(?,?)", name, value)

    # Records

    def calls(self, job_id: str) -> list[Call]:
        rows = self.store.db.all(
            "select job_id, role, model, switched_from, input_tokens, output_tokens, seconds, time"
            " from model_calls where job_id=? order by id",
            job_id,
        )
        return [Call.model_validate(dict(row)) for row in rows]

    def used(self, job_id: str) -> int:
        row = self.store.db.one(
            "select coalesce(sum(input_tokens + output_tokens), 0) as total from model_calls"
            " where job_id=?",
            job_id,
        )
        return int(row["total"])

    # Sending

    async def send(
        self,
        caller: Model,
        system: str,
        prompt: str,
        images: tuple[Image, ...],
        schema: dict[str, Any] | None,
        search: bool,
    ) -> tuple[Raw, str]:
        settings = self.settings(caller.who)
        first = settings.model
        choices = [first] if first == LITE else [first, LITE]
        # A model that just failed is skipped, unless there is nothing else.
        now_ = time.monotonic()
        choices = [c for c in choices if self._resting.get(c, 0) <= now_] or choices[-1:]
        last = ""
        for model in choices:
            ask = Ask(
                model=model,
                system=system,
                prompt=prompt,
                thinking=THINKING[settings.effort],
                images=images,
                schema_=schema,
                search=search,
            )
            switched = first if model != first else None
            if switched:
                self._event(caller, "model_switched", model=model, instead_of=first)
            most = LAST_ATTEMPTS if model == choices[-1] else ATTEMPTS
            for attempt in range(most):
                if self.used(caller.job_id) >= self.limits.job_token_limit:
                    raise OutOfTokens(f"the job used its {self.limits.job_token_limit} tokens")
                try:
                    return await self._queued(caller, ask, switched), model
                except TooBusy as busy:
                    last = str(busy)
                    hung = busy.slow and model != choices[-1]
                    if attempt + 1 == most or hung:
                        self._resting[model] = time.monotonic() + REST_SECONDS
                        break
                    wait = min(busy.wait or 2.0 ** (attempt + 1), MOST_WAIT)
                    wait *= 1 + random.random() / 4
                    self._event(caller, "waiting_for_ai", model=model, seconds=round(wait, 1))
                    await self._sleep(wait)
        raise Unavailable(f"the AI is busy: {' and '.join(choices)} refused ({last[:200]})")

    async def _queued(self, caller: Model, ask: Ask, switched: str | None) -> Raw:
        line = self._lines.get(ask.model)
        if line is None:
            limits = self.limits.models.get(ask.model, ModelLimits())
            line = self._lines[ask.model] = _Line(limits)
        if line.running.locked():
            self._event(caller, "waiting_for_ai", model=ask.model, seconds=None)
        async with line.running:
            while delay := line.delay():
                self._event(caller, "waiting_for_ai", model=ask.model, seconds=round(delay, 1))
                await self._sleep(delay)
                # A stand-in sleep returns at once, so the oldest start is dropped by hand.
                if line.started:
                    line.started.popleft()
            started = time.monotonic()
            notice = asyncio.get_running_loop().call_later(
                SLOW_AFTER,
                lambda: self._event(caller, "waiting_for_ai", model=ask.model, seconds=None),
            )
            try:
                raw = await self.provider.send(ask)
            finally:
                notice.cancel()
            self._record(caller, ask.model, switched, raw, time.monotonic() - started)
            return raw

    def _record(
        self, caller: Model, model: str, switched: str | None, raw: Raw, seconds: float
    ) -> None:
        if self.store.db.closing:
            return
        with self.store.db.change() as change:
            change.execute(
                "insert into model_calls(job_id, role, model, switched_from, input_tokens,"
                " output_tokens, seconds, time) values(?,?,?,?,?,?,?,?)",
                caller.job_id,
                caller.who,
                model,
                switched,
                raw.input_tokens,
                raw.output_tokens,
                round(seconds, 3),
                now(),
            )
            change.event(
                caller.job_id,
                "model_called",
                role=caller.who,
                model=model,
                tokens=raw.input_tokens + raw.output_tokens,
                seconds=round(seconds, 3),
            )

    def _event(self, caller: Model, kind: str, **data: str | float | None) -> None:
        self.store.job_event(caller.job_id, kind, role=caller.who, **data)
