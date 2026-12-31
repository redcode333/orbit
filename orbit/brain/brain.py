"""One queue for every model call: limits, retries, checked answers and a record of each."""

import asyncio
import random
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from orbit.brain.provider import Ask, Image, Provider, ProviderError, Raw, TooBusy
from orbit.brain.settings import COUNTS, EFFORT, TRIES, RoleSettings, Who
from orbit.config import Limits, ModelLimits
from orbit.db import now
from orbit.models import Frozen
from orbit.store import Store
from orbit.visitor import VISITOR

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


class OverBudget(BrainError):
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
    levels: tuple[str, ...] = ()


class Reply[T](Frozen):
    value: T
    model: str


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

    def __init__(
        self,
        brain: "Brain",
        job_id: str,
        who: Who,
        name: str | None = None,
        quick: bool = False,
    ) -> None:
        # Someone is waiting to hear the answer: the lightest model first, thinking little.
        self.quick = quick
        self._brain = brain
        self.name = name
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
            raw, model = await self._brain.send(self, system, asked, images, schema)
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
            return Reply[T](value=value, model=model)
        raise AssertionError("unreachable")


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

    def model(self, job_id: str, who: Who, name: str | None = None, quick: bool = False) -> Model:
        return Model(self, job_id, who, name, quick)

    # Settings

    async def models(self) -> list[ModelInfo]:
        """Every model we know of, marked usable only if its connector answers and offers it."""
        catalog = self.provider.catalog
        known = [model.name for model in catalog.models]
        try:
            offered = await self.provider.models()
        except ProviderError as error:
            return [ModelInfo(name=name, usable=False, why=str(error)[:200]) for name in known]
        found: list[ModelInfo] = []
        for name in dict.fromkeys([*known, *offered]):
            model = catalog.find(name)
            found.append(
                ModelInfo(
                    name=name,
                    usable=name in offered,
                    why="" if name in offered else "not offered",
                    levels=model.levels if model else (),
                )
            )
        return found

    def settings(self, who: Who) -> RoleSettings:
        row = self.store.db.one("select model, effort, tries from team where role=?", who)
        # A model saved while another company was connected means nothing to this one.
        if row is None or self.provider.catalog.find(row["model"]) is None:
            model = self.provider.catalog.defaults[who]
            effort = self.provider.catalog.level(model, EFFORT)
            return RoleSettings(model=model, effort=effort, tries=TRIES, count=self.count(who))
        return RoleSettings(**dict(row), count=self.count(who))

    def chosen(self, who: Who) -> bool:
        return self.store.db.one("select 1 from team where role=?", who) is not None

    def save(self, who: Who, model: str, effort: str, tries: int = TRIES) -> None:
        with self.store.db.change() as change:
            change.execute("insert or replace into team values(?,?,?,?)", who, model, effort, tries)

    def tries(self, who: Who) -> int:
        return self.settings(who).tries

    def count(self, who: Who) -> int:
        """The most helpers of this kind a job may use. Orbit is always one."""
        # A visitor gets one of each, whatever the owner has set.
        if who == Who.ORBIT or VISITOR.get():
            return 1
        row = self.store.db.one("select value from options where name=?", f"count:{who}")
        return int(row["value"]) if row else COUNTS[who]

    def always_all(self) -> bool:
        if VISITOR.get():
            return False
        row = self.store.db.one("select value from options where name='always_all'")
        return bool(row and row["value"] == "1")

    def option(self, name: str, value: str) -> None:
        with self.store.db.change() as change:
            change.execute("insert or replace into options values(?,?)", name, value)

    def daily_limit(self) -> float:
        row = self.store.db.one("select value from options where name='daily_limit'")
        return float(row["value"]) if row else self.limits.daily_usd

    def spent_today(self) -> float:
        """What today's calls cost at list price, by the UTC day."""
        row = self.store.db.one(
            "select coalesce(sum(usd), 0) as total from spend where time>=?", now()[:10]
        )
        return float(row["total"])

    def cost(self, job_id: str) -> float:
        row = self.store.db.one(
            "select coalesce(sum(usd), 0) as total from spend where job_id=?", job_id
        )
        return float(row["total"])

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
    ) -> tuple[Raw, str]:
        settings = self.settings(caller.who)
        catalog = self.provider.catalog
        first = settings.model
        choices = catalog.chain(first)
        effort = settings.effort
        # A model the owner chose for Orbit is used, however long it takes.
        if caller.quick and not self.chosen(caller.who):
            choices = tuple(reversed([model.name for model in catalog.models]))
            first, effort = choices[0], "minimal"
        # A model that just failed is skipped, unless there is nothing else.
        now_ = time.monotonic()
        awake = [c for c in choices if self._resting.get(c, 0) <= now_]
        choices = tuple(awake) or choices[-1:]
        last = ""
        for model in choices:
            ask = Ask(
                model=model,
                system=system,
                prompt=prompt,
                thinking=catalog.level(model, effort),
                images=images,
                schema_=schema,
            )
            switched = first if model != first else None
            if switched:
                self._event(caller, "model_switched", model=model, instead_of=first)
            most = LAST_ATTEMPTS if model == choices[-1] else ATTEMPTS
            for attempt in range(most):
                if self.used(caller.job_id) >= self.limits.job_token_limit:
                    raise OutOfTokens(f"the job used its {self.limits.job_token_limit} tokens")
                self._check_budget(caller)
                try:
                    return await self._queued(caller, ask, switched), model
                except TooBusy as busy:
                    last = str(busy)
                    # Asked to wait longer than we would: a day's quota is used up.
                    spent = (busy.wait or 0) > MOST_WAIT
                    hung = busy.slow and model != choices[-1]
                    if attempt + 1 == most or hung or spent:
                        rest = busy.wait if spent and busy.wait else REST_SECONDS
                        self._resting[model] = time.monotonic() + rest
                        break
                    wait = busy.wait or 2.0 ** (attempt + 1)
                    wait = min(wait, MOST_WAIT) * (1 + random.random() / 4)
                    self._event(caller, "waiting_for_ai", model=model, seconds=round(wait, 1))
                    await self._sleep(wait)
        raise Unavailable(f"the AI is busy: {' and '.join(choices)} refused ({last[:200]})")

    def _check_budget(self, caller: Model) -> None:
        limit = self.daily_limit()
        if self.spent_today() >= limit:
            why = f"paused: today's limit of ${limit:g} is reached"
            self._event(caller, "paused", text=why)
            raise OverBudget(why)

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
            usd = self.provider.catalog.cost(
                model, raw.input_tokens, raw.output_tokens, datetime.now(UTC).date()
            )
            change.execute(
                "insert into spend(job_id, usd, time) values(?,?,?)", caller.job_id, usd, now()
            )
            change.event(
                caller.job_id,
                "model_called",
                role=caller.who,
                name=caller.name,
                model=model,
                tokens=raw.input_tokens + raw.output_tokens,
                seconds=round(seconds, 3),
            )

    def _event(self, caller: Model, kind: str, **data: str | float | None) -> None:
        self.store.job_event(caller.job_id, kind, role=caller.who, name=caller.name, **data)
