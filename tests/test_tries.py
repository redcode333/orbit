"""Several answers side by side: broken ones are dropped by plain code, and the pick is kept."""

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest

from orbit.brain.provider import Ask
from orbit.models import Role
from orbit.states import JobState
from orbit.tries import PICK, broken
from orbit.view import view

from .test_swarm import World, move, reach

PAGE = "<style>h1{color:#123}</style><h1>Sale on Friday</h1>"


@pytest.fixture
async def world(tmp_path: Path) -> AsyncGenerator[World]:
    made = World(tmp_path)
    yield made
    await made.engine.close()


def drafting(world: World, bodies: dict[str, str]) -> list[str]:
    """Each direction gets its own body."""
    seen: list[str] = []
    usual = world.script

    def answer(ask: Ask) -> str:
        if "You are one of several Builders" not in ask.system:
            return usual(ask)
        seen.append(ask.prompt)
        way = ask.prompt.split("Your direction: ")[1].split("\n")[0]
        return json.dumps({"title": way, "body": bodies[way]})

    world.model.otherwise = answer
    return seen


async def again(seen: list[str], count: int) -> None:
    """Until the next round of Builders has been asked."""
    for _ in range(500):
        if len(seen) >= count:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"only {len(seen)} were asked")


@pytest.mark.parametrize(
    "body",
    [
        "<script>alert(1)</script><p>hi</p>",
        "<p onclick='x()'>hi</p>",
        "<img src='https://elsewhere.example/a.png'><p>hi</p>",
        "<style>body{background:url(//elsewhere.example/a)}</style><p>hi</p>",
        "<a href='javascript:x()'>hi</a>",
        "<form><p>hi</p></form>",
        "<style>p{}</style>",
        "",
    ],
)
def test_a_page_that_runs_fetches_or_shows_nothing_is_broken(body: str) -> None:
    assert broken("page", body, "a poster")


def test_good_tries_pass_and_made_up_figures_do_not() -> None:
    drawn = "<p>hi</p><svg xmlns='http://www.w3.org/2000/svg'><circle r='4'/></svg>"
    assert not broken("page", drawn, "a poster")
    assert not broken("page", PAGE, "a poster for Friday")
    assert not broken("words", "Come on Friday, 20% off.", "invite them, 20% off")
    assert "made up" in broken("words", "Come at 7, 20% off.", "invite them, 20% off")


async def test_the_owner_gets_the_good_ones_and_keeps_one(world: World) -> None:
    ways = ["warm", "short", "formal"]
    world.script.moves = [move("tries", kind="words", ways=ways)]
    drafting(world, {"warm": "Do come!", "short": "Come at 9.", "formal": "Please attend."})
    job_id = world.engine.submit("word an invitation").id
    await reach(world.engine, job_id, JobState.QUESTION, JobState.FAILED)
    seen = view(world.engine.job_events(job_id), public=False)
    # "Come at 9" made up a time, so only two are offered.
    assert [t["title"] for t in seen["tries"]] == ["warm", "formal"]
    assert seen["picking"] and seen["question"]["text"] == PICK
    world.engine.answer(job_id, seen["tries"][1]["reply"])
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert job.summary == "You picked formal.\n\nPlease attend."


async def test_asking_for_a_change_makes_a_new_round(world: World) -> None:
    world.script.moves = [move("tries", kind="page", ways=["bold", "quiet"])]
    seen = drafting(world, {"bold": PAGE, "quiet": "<p>Friday</p>"})
    job_id = world.engine.submit("design a poster for Friday").id
    await reach(world.engine, job_id, JobState.QUESTION, JobState.FAILED)
    world.engine.answer(job_id, "make it blue")
    await again(seen, 4)
    await reach(world.engine, job_id, JobState.QUESTION, JobState.FAILED)
    assert any("asked for this change: make it blue" in prompt for prompt in seen)
    world.engine.answer(job_id, "Builder 1")
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert (job.summary or "").startswith("You picked bold.")


async def test_a_visitor_gets_one_and_is_not_asked(world: World) -> None:
    world.script.moves = [move("tries", kind="words", ways=["warm", "short"])]
    drafting(world, {"warm": "Do come!", "short": "Come."})
    job_id = world.engine.submit("word an invitation", "stranger", "1.2.3.4").id
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert job.summary == "Do come!"
    assert [t.helper for t in job.tasks] == [Role.BUILDER]


async def test_nothing_usable_is_said_plainly(world: World) -> None:
    world.script.moves = [move("tries", kind="page", ways=["bold"])]
    drafting(world, {"bold": "<script>x</script>"})
    job = await world.finish("design a poster")
    assert job.state == JobState.FAILED
