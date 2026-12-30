import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from pydantic import BaseModel

from orbit.brain.brain import BadAnswer, Brain, OutOfTokens, OverBudget, Unavailable
from orbit.brain.provider import ProviderError, TooBusy
from orbit.brain.settings import Who
from orbit.config import Limits
from orbit.db import Database
from orbit.store import Store

from .fake_model import FakeProvider
from .scripted import until

FLASH, LITE = "gemini-3.8-flash", "gemini-3.5-flash-lite"
MIDDLE = "gemini-3.6-flash"


class Shape(BaseModel):
    answer: int


@pytest.fixture
async def store(tmp_path: Path) -> AsyncGenerator[Store]:
    db = Database(tmp_path / "o.db")
    yield Store(db)
    db.close()


def brain_with(store: Store, provider: FakeProvider, **limits: object) -> tuple[Brain, list[float]]:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    brain = Brain(provider, Limits.model_validate(limits), sleep=sleep)
    brain.attach(store)
    return brain, waits


def kinds(store: Store) -> list[str]:
    return [event.kind for event in store.events()]


async def test_the_answer_is_checked_and_recorded(store: Store) -> None:
    provider = FakeProvider('{"answer": 42}')
    brain, _ = brain_with(store, provider)
    job = store.create_job("x")
    reply = await brain.model(job, Who.BUILDER).ask("what?", Shape)
    assert reply.value.answer == 42
    assert provider.asked[0].model == FLASH and provider.asked[0].thinking == "medium"
    (call,) = brain.calls(job)
    assert (call.role, call.model, call.input_tokens, call.output_tokens) == (
        "builder",
        FLASH,
        10,
        5,
    )
    assert call.seconds >= 0


async def test_scout_and_breaker_start_on_the_lighter_model(store: Store) -> None:
    brain, _ = brain_with(store, FakeProvider())
    assert brain.settings(Who.SCOUT).model == brain.settings(Who.BREAKER).model == LITE
    assert brain.settings(Who.ORBIT).model == brain.settings(Who.BUILDER).model == FLASH


async def test_effort_and_tries_are_separate_and_saved(store: Store) -> None:
    provider = FakeProvider('{"answer": 1}')
    brain, _ = brain_with(store, provider)
    brain.save(Who.BUILDER, FLASH, "high", tries=5)
    again, _ = brain_with(store, provider)
    assert (again.settings(Who.BUILDER).effort, again.tries(Who.BUILDER)) == ("high", 5)
    assert (again.tries(Who.SCOUT), again.settings(Who.BUILDER).count) == (3, 5)
    await again.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)
    assert provider.asked[0].thinking == "high"


def test_a_level_a_model_lacks_becomes_the_nearest_it_has() -> None:
    catalog = FakeProvider.catalog
    assert catalog.level(FLASH, "minimal") == "low"
    assert catalog.level(FLASH, "xhigh") == "high"
    assert catalog.level(LITE, "minimal") == "minimal"


async def test_a_busy_model_falls_back_through_the_middle_one(store: Store) -> None:
    provider = FakeProvider(*[TooBusy(None)] * 6, '{"answer": 1}')
    brain, _ = brain_with(store, provider)
    reply = await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)
    assert reply.model == LITE
    assert [ask.model for ask in provider.asked] == [FLASH] * 3 + [MIDDLE] * 3 + [LITE]


async def test_a_used_up_day_is_not_waited_for_and_is_remembered(store: Store) -> None:
    used_up = TooBusy(50_000, "daily quota")
    provider = FakeProvider(used_up, used_up, '{"answer": 1}', '{"answer": 2}')
    brain, waits = brain_with(store, provider)
    job = store.create_job("x")
    await brain.model(job, Who.BUILDER).ask("q", Shape)
    await brain.model(job, Who.BUILDER).ask("q", Shape)
    assert not waits
    assert [ask.model for ask in provider.asked] == [FLASH, MIDDLE, LITE, LITE]


async def test_calls_cost_money_and_stop_at_the_daily_limit(store: Store) -> None:
    provider = FakeProvider('{"answer": 1}')
    brain, _ = brain_with(store, provider, daily_usd=0.00001)
    job = store.create_job("x")
    await brain.model(job, Who.BUILDER).ask("q", Shape)
    assert brain.cost(job) == brain.spent_today() > 0
    with pytest.raises(OverBudget, match="paused"):
        await brain.model(job, Who.BUILDER).ask("q", Shape)
    assert "paused" in kinds(store) and len(provider.asked) == 1


async def test_bad_json_is_asked_about_once_with_the_error(store: Store) -> None:
    provider = FakeProvider("not json", '{"answer": 7}')
    brain, _ = brain_with(store, provider)
    job = store.create_job("x")
    assert (await brain.model(job, Who.BUILDER).ask("q", Shape)).value.answer == 7
    assert "Invalid JSON" in provider.asked[1].prompt
    assert len(brain.calls(job)) == 2


async def test_bad_json_twice_fails_clearly(store: Store) -> None:
    brain, _ = brain_with(store, FakeProvider('{"answer": "many"}', '{"other": 1}'))
    with pytest.raises(BadAnswer, match="twice"):
        await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)


async def test_too_many_requests_waits_as_told_with_jitter(store: Store) -> None:
    provider = FakeProvider(TooBusy(12), '{"answer": 1}')
    brain, waits = brain_with(store, provider)
    await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)
    assert len(waits) == 1 and 12 <= waits[0] <= 15
    assert "waiting_for_ai" in kinds(store)


async def test_a_model_that_stays_busy_is_swapped_for_the_lighter_one(store: Store) -> None:
    provider = FakeProvider(TooBusy(None), TooBusy(None), TooBusy(None), '{"answer": 1}')
    brain, _ = brain_with(store, provider)
    job = store.create_job("x")
    reply = await brain.model(job, Who.BUILDER).ask("q", Shape)
    assert reply.model == MIDDLE
    assert [ask.model for ask in provider.asked] == [FLASH, FLASH, FLASH, MIDDLE]
    assert "model_switched" in kinds(store)
    assert brain.calls(job)[-1].switched_from == FLASH


async def test_when_every_model_is_busy_it_says_so(store: Store) -> None:
    brain, _ = brain_with(store, FakeProvider(*[TooBusy(1)] * (3 + 3 + 6)))
    with pytest.raises(Unavailable, match="busy"):
        await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)


async def test_the_last_model_is_given_longer_than_the_first(store: Store) -> None:
    provider = FakeProvider(*[TooBusy(None)] * 11, '{"answer": 1}')
    brain, waits = brain_with(store, provider)
    reply = await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)
    assert reply.model == LITE and len(provider.asked) == 12
    # With nowhere else to go, it waits out about a minute of overload.
    assert sum(waits[4:]) >= 60


async def test_other_errors_are_not_retried(store: Store) -> None:
    provider = FakeProvider(ProviderError("bad request"))
    brain, _ = brain_with(store, provider)
    with pytest.raises(ProviderError):
        await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)
    assert len(provider.asked) == 1


async def test_a_job_stops_at_its_token_limit(store: Store) -> None:
    provider = FakeProvider('{"answer": 1}', '{"answer": 2}')
    brain, _ = brain_with(store, provider, job_token_limit=15)
    job = store.create_job("x")
    model = brain.model(job, Who.BUILDER)
    await model.ask("q", Shape)
    with pytest.raises(OutOfTokens, match="15"):
        await model.ask("q", Shape)
    assert len(provider.asked) == 1
    await brain.model(store.create_job("y"), Who.BUILDER).ask("q", Shape)


async def test_calls_queue_within_the_models_limit(store: Store) -> None:
    provider = FakeProvider(*['{"answer": 1}'] * 6)
    brain, _ = brain_with(store, provider, models={FLASH: {"at_once": 2, "per_minute": 1000}})
    model = brain.model(store.create_job("x"), Who.BUILDER)
    await asyncio.gather(*(model.ask("q", Shape) for _ in range(6)))
    assert provider.most_running == 2
    assert "waiting_for_ai" in kinds(store)


async def test_calls_beyond_the_rate_per_minute_wait(store: Store) -> None:
    provider = FakeProvider(*['{"answer": 1}'] * 3)
    brain, waits = brain_with(store, provider, models={FLASH: {"at_once": 9, "per_minute": 2}})
    model = brain.model(store.create_job("x"), Who.BUILDER)
    for _ in range(3):
        await model.ask("q", Shape)
    assert len(waits) == 1 and 0 < waits[0] <= 60


async def test_cancelling_cancels_the_call_and_frees_its_place(store: Store) -> None:
    provider = FakeProvider()
    provider.hang = True
    brain, _ = brain_with(store, provider, models={FLASH: {"at_once": 1, "per_minute": 1000}})
    model = brain.model(store.create_job("x"), Who.BUILDER)
    first = asyncio.create_task(model.ask("q", Shape))
    await until(lambda: provider.running == 1)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert provider.cancelled == 1
    provider.hang = False
    provider.answers.append('{"answer": 1}')
    async with asyncio.timeout(1):
        await model.ask("q", Shape)


async def test_a_model_that_hangs_is_swapped_at_once(store: Store) -> None:
    provider = FakeProvider(TooBusy(None, "no answer in time", slow=True), '{"answer": 1}')
    brain, waits = brain_with(store, provider)
    reply = await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)
    assert reply.model == MIDDLE and not waits
    assert [ask.model for ask in provider.asked] == [FLASH, MIDDLE]


async def test_a_model_just_given_up_on_is_not_tried_again_for_a_while(store: Store) -> None:
    provider = FakeProvider(TooBusy(None, slow=True), '{"answer": 1}', '{"answer": 2}')
    brain, _ = brain_with(store, provider)
    job = store.create_job("x")
    await brain.model(job, Who.BUILDER).ask("q", Shape)
    await brain.model(job, Who.BUILDER).ask("q", Shape)
    assert [ask.model for ask in provider.asked] == [FLASH, MIDDLE, MIDDLE]
    assert brain.calls(job)[-1].switched_from == FLASH


async def test_a_slow_call_says_it_is_waiting(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("orbit.brain.brain.SLOW_AFTER", 0.001)
    brain, _ = brain_with(store, FakeProvider('{"answer": 1}'))
    await brain.model(store.create_job("x"), Who.BUILDER).ask("q", Shape)
    assert "waiting_for_ai" in kinds(store)
