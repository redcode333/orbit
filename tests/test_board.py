from collections.abc import Generator
from pathlib import Path

import pytest

from orbit.board import Board, Lesson
from orbit.brain.brain import Brain
from orbit.config import Limits
from orbit.db import Database
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.memory.record import Kind
from orbit.models import Role
from orbit.store import Store

from .fake_model import FakeProvider

EXACT = Lesson(
    case='split(**{"total": 10, "people": 3})',
    wrong="a program gave 3.33 three times",
    fix="hand the leftover cent to the first payer",
)


@pytest.fixture
def store(tmp_path: Path) -> Generator[Store]:
    database = Database(tmp_path / "o.db")
    yield Store(database)
    database.close()


@pytest.fixture
def board(store: Store) -> Board:
    brain = Brain(FakeProvider(), Limits())
    brain.attach(store)
    return Board(brain, Memory(LocalMemory(), "me"))


@pytest.mark.parametrize(
    "lesson",
    [
        Lesson(case="the bill job", wrong="it failed", fix="passed the checks"),
        Lesson(case="split(10, 3)", wrong="it failed", fix="fixed the problem and tests passed"),
        Lesson(case="splitting bills", wrong="wrong rounding", fix="rounded the cents first"),
    ],
)
async def test_a_vague_lesson_is_refused(board: Board, store: Store, lesson: Lesson) -> None:
    job = store.create_job("x")
    assert not await board.tell(job, "Builder 1", Role.BUILDER, lesson, proven=True)
    assert board.memory and not await board.memory.every(Kind.LESSONS)


async def test_another_helper_sees_a_finding_at_once_and_it_is_recorded(
    board: Board, store: Store
) -> None:
    job = store.create_job("x")
    assert await board.tell(job, "Builder 4", Role.BUILDER, EXACT)
    assert not await board.ask(job, "Builder 4", Role.BUILDER, "split people")
    (found,) = await board.ask(job, "Builder 1", Role.BUILDER, "split people")
    assert found.startswith("(from Builder 4) For split")
    used = [e.data for e in store.events() if e.kind == "finding_used"]
    assert (used[0]["name"], used[0]["sender"]) == ("Builder 1", "Builder 4")


async def test_the_breaker_is_given_nothing_a_builder_wrote(board: Board, store: Store) -> None:
    job, later = store.create_job("x"), store.create_job("y")
    await board.tell(job, "Builder 4", Role.BUILDER, EXACT, proven=True)
    assert not await board.ask(job, "Breaker 1", Role.BREAKER, "split people")
    assert not await board.ask(later, "Breaker 1", Role.BREAKER, "split people")
    assert await board.ask(later, "Builder 1", Role.BUILDER, "split(total, people)")


async def test_only_a_proven_fix_goes_to_long_term_memory(board: Board, store: Store) -> None:
    job = store.create_job("x")
    await board.tell(job, "Builder 1", Role.BUILDER, EXACT.model_copy(update={"fix": ""}))
    assert board.memory and not await board.memory.every(Kind.LESSONS)
    await board.tell(job, "Builder 1", Role.BUILDER, EXACT, proven=True)
    assert [r.proven for r in await board.memory.every(Kind.LESSONS)] == [True]


async def test_a_lesson_about_another_function_is_not_handed_out(
    board: Board, store: Store
) -> None:
    job, later = store.create_job("x"), store.create_job("y")
    await board.tell(job, "Builder 4", Role.BUILDER, EXACT, proven=True)
    vat = "calculate_vat(amount, rate) add tax to the total the people split"
    assert not await board.ask(later, "Builder 1", Role.BUILDER, vat)
    assert await board.ask(later, "Builder 1", Role.BUILDER, "split(total, people)")
