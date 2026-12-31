"""Orbit decides for itself what a request needs. Plain code holds it to its limits."""

import json
from typing import Any

from orbit.contract import Case, Contract, Field
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.numbers import gamed
from orbit.states import JobState
from orbit.tools import Tool, keep_tool

from .scripted import reach, until
from .test_swarm import World, found, move, page, plan, settling, world

__all__ = ["world"]

PHONES = (
    page("https://a.example", "Phone A has the longer battery life"),
    page("https://b.example", "Phone B has the better camera"),
)


def cited(quote: str, url: str) -> dict[str, str]:
    return {"quote": quote, "url": url}


def roles(job: Any) -> set[str]:
    return {str(task.helper) for task in job.tasks}


async def test_it_can_reply_with_no_helpers_at_all(world: World) -> None:
    world.script.moves = [move("reply", reply="I am flattered, but I am a program.")]
    job = await world.finish("marry me")
    assert job.state == JobState.DONE and not job.tasks
    assert job.summary == "I am flattered, but I am a program."
    assert not world.finder.queries


async def test_a_comparison_is_researched_and_says_there_is_no_single_answer(
    world: World,
) -> None:
    world.script.search = PHONES
    real = cited("Phone B has the better camera", "https://b.example")
    invented = cited("Phone A wins every test", "https://a.example")
    world.script.moves = [
        move("research", questions=["Phone A against Phone B"]),
        move("reply", reply="A lasts longer, B takes better photos.", one_answer=False,
             sources=[real, invented]),
    ]  # fmt: skip
    job = await world.finish("which phone is better, A or B?")
    summary = job.summary or ""
    assert job.state == JobState.DONE, job.why
    assert roles(job) == {"scout"}
    assert summary.startswith("There is no single right answer")
    assert "https://b.example" in summary and "wins every test" not in summary


async def test_a_number_no_page_showed_is_named_in_a_reply(world: World) -> None:
    world.script.search = PHONES
    world.script.moves = [
        move("research", questions=["price of Phone A"]),
        move("reply", reply="Phone A costs 799.", sources=[]),
    ]
    job = await world.finish("what does Phone A cost?")
    assert "Not checked: 799" in (job.summary or "")


async def test_it_may_look_again_twice_and_then_has_to_ask_with_sources(world: World) -> None:
    world.script.search = PHONES
    world.script.moves = [move("research", questions=["sharper"])]
    job_id = world.engine.submit("which is it?").id
    await reach(world.engine, job_id, JobState.QUESTION)
    assert len(world.finder.queries) == 3
    asked = world.told("question_asked")[0]["text"]
    assert "https://a.example" in asked and "https://b.example" in asked
    await world.engine.stop(job_id)


async def test_it_can_ask_first_and_carry_on_with_the_answer(world: World) -> None:
    world.script.moves = [
        move("ask", question="What did each dish cost?"),
        move("reply", reply="Then each pays 5."),
    ]
    job_id = world.engine.submit("split the bill").id
    await reach(world.engine, job_id, JobState.QUESTION)
    world.engine.answer(job_id, "10 in all, two of us")
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert job.state == JobState.DONE and "Then each pays 5." in (job.summary or "")
    assert "10 in all, two of us" in world.prompts("deciding what a request needs")[-1]


async def test_it_cannot_keep_asking(world: World) -> None:
    world.script.moves = [move("ask", question="And?")]
    job_id = world.engine.submit("x").id
    for count in range(1, 4):
        await until(lambda: len(world.told("question_asked")) == count)  # noqa: B023
        world.engine.answer(job_id, "that is all")
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert job.state == JobState.FAILED and "no answer" in (job.why or "")


async def test_a_reply_with_nothing_in_it_is_not_done(world: World) -> None:
    world.script.moves = [move("reply", reply="  ")]
    job = await world.finish("x")
    assert job.state == JobState.FAILED and "no answer" in (job.why or "")


async def test_research_can_lead_to_building(world: World) -> None:
    world.script.search = (page("https://a.example", "there are 4"),)
    world.script.moves = [
        move("research", questions=["how many"]),
        move("build"),
    ]
    world.script.plan = plan(asked='{"total": 90, "people": 4}', builders=1)
    job = await world.finish("split 90 between 4")
    assert job.state == JobState.DONE, job.why
    assert {"scout", "builder", "judge"} <= roles(job)
    assert "For your numbers: 22.50" in (job.summary or "")


async def test_a_looked_up_word_written_into_a_program_is_not_saved() -> None:
    contract = Contract(
        function="newest",
        inputs=(Field(name="version", type="string", meaning="the release"),),
        output="the version",
        rules=(),
        examples=(),
        values=("3.2-beta",),
    )
    memory = Memory(LocalMemory(), "owner")
    baked = Tool(contract=contract, program="def newest(version='3.2-beta'):\n    return version",
                 cases=())  # fmt: skip
    assert await keep_tool(memory, "job", "newest version", baked) is None
    passed = baked.model_copy(update={"program": "def newest(version):\n    return version"})
    assert await keep_tool(memory, "job", "newest version", passed)


def test_the_moves_the_model_can_make_are_in_its_schema() -> None:
    from orbit.think import Move

    wanted = {
        "reply",
        "research",
        "build",
        "ask",
        "check",
        "files",
        "note",
        "tries",
        "skills",
        "pr",
        "saved",
        "inspect",
    }
    assert set(
        json.loads(json.dumps(Move.model_json_schema()))["properties"]["action"]["enum"]
    ) == (wanted)


async def test_a_sum_the_model_did_itself_is_sent_back_to_be_built(world: World) -> None:
    world.script.moves = [move("reply", reply="Each pays 22.50."), move("build")]
    world.script.plan = plan(asked='{"total": 90, "people": 4}', builders=1)
    job = await world.finish("split 90 between 4")
    assert "judge" in roles(job) and job.state == JobState.DONE, job.why
    again = world.prompts("deciding what a request needs")[1]
    assert "22.5" in again and "build" in again


async def test_it_is_sent_back_only_once(world: World) -> None:
    world.script.moves = [move("reply", reply="About 7.")]
    job = await world.finish("how many?")
    assert job.state == JobState.DONE and "Not checked: 7" in (job.summary or "")
    assert len(world.prompts("deciding what a request needs")) == 2


def test_a_program_written_to_the_tests_is_found() -> None:
    cases = [Case.make(given={"amount": 2000, "rate": 5.255}, expected=105.11, error=False, rule=1)]
    special = (
        "def f(amount, rate):\n"
        "    if amount == 2000 and rate == 5.255:\n"
        "        return 105.11\n"
        "    return round(amount * rate / 100, 2)"
    )
    honest = "def f(amount, rate):\n    return round(amount * rate / 100, 2)"
    assert gamed(special, cases, ["Interest is rounded to 2 places."])
    assert not gamed(honest, cases, ["Interest is rounded to 2 places."])
    # A constant the rules name belongs in the code.
    yearly = "def f(amount, rate):\n    return amount / 2000"
    assert not gamed(yearly, cases, ["The amount is split into 2000 parts."])


async def test_a_program_that_answers_the_tests_by_heart_does_not_pass(world: World) -> None:
    heart = "def split(total, people):\n    if total == 10 and people == 2:\n        return 5\n"
    world.script.programs = [heart + "    return total / people if people else {}['x']"]
    world.script.fixed = world.script.programs[0]
    job = await world.finish("split a bill")
    assert job.state == JobState.FAILED and "its code" in (job.why or "")


async def test_pages_that_agree_but_are_not_official_get_one_more_look(world: World) -> None:
    world.script.plan = plan(needs_web=True, asked='{"total": 90}', builders=1)
    world.script.search = (page("https://blog.example", "there are 5"),)
    world.script.settlings = [settling(found(5, "https://blog.example"))]
    job = await world.finish("split a bill of 90")
    assert job.state == JobState.DONE, job.why
    assert len(world.finder.queries) == 2
    assert not world.told("question_asked")
    assert "people = 5, from https://blog.example" in (job.summary or "")


async def test_a_value_pages_give_is_searched_again_whatever_the_model_calls_it(
    world: World,
) -> None:
    world.script.plan = plan(asked='{"total": 90}', builders=1)
    world.script.search = (
        page("https://a.example", "there are 3"),
        page("https://b.example", "there are 5"),
    )
    seen = [found(3, "https://a.example"), found(5, "https://b.example")]
    world.script.settlings = [settling(*seen, web=False)]
    job_id = world.engine.submit("split a bill of 90").id
    await reach(world.engine, job_id, JobState.QUESTION)
    assert len(world.finder.queries) == 3
    await world.engine.stop(job_id)
