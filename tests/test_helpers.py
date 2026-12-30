"""The real helpers and coordinator, with a fake model and a fake cloud."""

import json
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest

from orbit.brain.brain import Brain
from orbit.brain.provider import Ask, Raw, Source
from orbit.config import Limits
from orbit.engine import Engine
from orbit.helpers.breaker import Breaker
from orbit.helpers.builder import Builder
from orbit.helpers.common import without_comments
from orbit.helpers.coordinator import SimpleCoordinator
from orbit.helpers.learner import Learner
from orbit.helpers.scout import Scout
from orbit.lab.lab import Lab
from orbit.memory.local import LocalMemory
from orbit.memory.memory import Memory
from orbit.memory.record import Kind
from orbit.models import JobView, Role
from orbit.states import JobState

from .fake_cloud import FakeCloud
from .fake_model import FakeProvider
from .scripted import reach, until

SECRET_THOUGHT = "trust-me-the-rounding-is-fine"
PROGRAM = f'def split():\n    """{SECRET_THOUGHT}"""\n    return 1  # {SECRET_THOUGHT}\n'
GOOD = json.dumps({"program": PROGRAM, "checks": "import main\nassert main.split() == 1"})
ATTACK = json.dumps({"attack": "import main\nmain.split()"})
NO_FACTS = json.dumps({"needs_facts": False})
LESSONS = json.dumps(
    {
        "worked": "Split chicken cost only between meat eaters.",
        "failed": None,
        "tool": "splits a dinner bill",
        "liked": None,
    }
)


class World:
    def __init__(self, folder: Path, provider: FakeProvider, cloud: FakeCloud) -> None:
        self.provider = provider
        self.cloud = cloud
        self.brain = Brain(provider, Limits.model_validate({"models": {}}))
        self.backend = LocalMemory()
        self.memory = Memory(self.backend, "me")
        self.lab = Lab(cloud, Limits(spare_copies=0), lock_folder=folder)
        self.engine = Engine(
            folder / "o.db",
            SimpleCoordinator(self.brain, self.memory),
            {
                Role.SCOUT: Scout(self.brain),
                Role.BUILDER: Builder(self.brain),
                Role.BREAKER: Breaker(self.brain),
            },
            Limits(),
            self.lab,
            self.brain,
            Learner(self.brain, self.memory),
        )

    async def finish(self, request: str) -> JobView:
        job_id = self.engine.submit(request).id
        return await reach(self.engine, job_id, JobState.DONE, JobState.FAILED)


@pytest.fixture
async def world(tmp_path: Path) -> AsyncGenerator[World]:
    made = World(tmp_path, FakeProvider(), FakeCloud())
    await made.lab.start()
    yield made
    await made.engine.close()
    await made.lab.close()


def prompts(world: World, containing: str) -> list[Ask]:
    return [ask for ask in world.provider.asked if containing in ask.system]


async def test_a_job_is_built_checked_attacked_and_done(world: World) -> None:
    world.provider.answers += [NO_FACTS, GOOD, ATTACK, LESSONS]
    job = await world.finish("split a dinner bill")
    assert job.state == JobState.DONE, job.why
    assert [t.helper for t in job.tasks] == [Role.BUILDER, Role.BREAKER]
    runs = [name for name, op in world.cloud.operations if op == "run"]
    assert len(runs) == 3 and runs[0] == runs[1] != runs[2], "the Breaker needs its own copy"
    assert "exited 0 in lab2-orbit-copy-" in (job.summary or "")


async def test_nothing_the_builder_thought_reaches_the_breaker(world: World) -> None:
    world.cloud.reports = [{"exit_code": 1, "stderr": SECRET_THOUGHT}]
    world.provider.answers += [NO_FACTS, GOOD, GOOD, ATTACK, LESSONS]
    job = await world.finish("split a dinner bill")
    assert job.state == JobState.DONE, job.why
    (attack,) = prompts(world, "You are Breaker")
    assert SECRET_THOUGHT not in attack.prompt and "def split" in attack.prompt


async def test_a_failed_run_is_fed_back_and_counted_as_a_try(world: World) -> None:
    world.cloud.reports = [{"exit_code": 1, "stderr": "AssertionError"}]
    world.provider.answers += [NO_FACTS, GOOD, GOOD, ATTACK, LESSONS]
    job = await world.finish("x")
    built = json.loads(job.tasks[0].result or "")
    assert built["tries"] == 2
    assert "AssertionError" in prompts(world, "You are Builder")[1].prompt


@pytest.mark.parametrize(
    "report",
    [{"exit_code": 1}, {"keys_opened": [".env"]}, {"connections": ["dns:x"]}, {"stopped": "time"}],
    ids=["exit", "keys", "network", "stopped"],
)
async def test_no_claim_of_success_without_a_clean_run(
    world: World, report: dict[str, object]
) -> None:
    world.cloud.reports = [report] * 3
    world.provider.answers += [NO_FACTS, GOOD, GOOD, GOOD, LESSONS]
    job = await world.finish("x")
    assert job.state == JobState.FAILED and len(job.tasks) == 1
    assert "after 3 tries" in (job.tasks[0].why or "")


async def test_checks_that_test_nothing_do_not_count(world: World) -> None:
    empty = json.dumps({"program": "x = 1", "checks": "print('all good')"})
    world.provider.answers += [NO_FACTS, empty, empty, empty, LESSONS]
    job = await world.finish("x")
    assert job.state == JobState.FAILED


async def test_a_program_the_breaker_breaks_is_failed(world: World) -> None:
    world.cloud.reports = [{}, {}, {"exit_code": 3, "stdout": "negative totals accepted"}]
    world.provider.answers += [NO_FACTS, GOOD, ATTACK, LESSONS]
    job = await world.finish("x")
    assert job.state == JobState.FAILED
    assert "negative totals accepted" in (job.why or "")


async def test_scout_returns_facts_with_links_and_writes_no_code(world: World) -> None:
    facts = Raw(text="VAT is 5%", sources=(Source(url="https://example.org/vat"),))
    world.provider.answers += [json.dumps({"needs_facts": True}), facts, GOOD, ATTACK, LESSONS]
    job = await world.finish("x")
    assert [t.helper for t in job.tasks] == [Role.SCOUT, Role.BUILDER, Role.BREAKER]
    assert world.provider.asked[1].search and world.provider.asked[1].schema_ is None
    assert "VAT is 5%" in prompts(world, "You are Builder")[0].prompt


async def test_the_lesson_is_saved_and_used_by_the_next_job(world: World) -> None:
    world.provider.answers += [NO_FACTS, GOOD, ATTACK, LESSONS]
    await world.finish("split a dinner bill with chicken")
    await until(lambda: any(e.kind == "memory_saved" for e in world.engine.events()))
    (lesson,) = [r for r in await world.memory.every(Kind.LESSONS)]
    assert lesson.proven
    world.provider.answers += [NO_FACTS, GOOD, ATTACK, LESSONS]
    await world.finish("divide the chicken dinner")
    used = [e for e in world.engine.events() if e.kind == "memory_used"]
    assert lesson.id in {e.data["memory"] for e in used}
    assert lesson.text in prompts(world, "You are Builder")[1].prompt
    assert lesson.text not in prompts(world, "You are Breaker")[1].prompt


def test_comments_and_docstrings_are_removed() -> None:
    assert SECRET_THOUGHT not in without_comments(PROGRAM)
    assert without_comments("def f():\n    'only words'\n") == "def f():\n    pass"


async def test_an_attack_that_names_no_fault_proves_nothing(world: World) -> None:
    world.cloud.reports = [{}, {}, {"exit_code": 3, "stdout": ""}]
    world.provider.answers += [NO_FACTS, GOOD, ATTACK, ATTACK, LESSONS]
    job = await world.finish("x")
    assert job.state == JobState.DONE
    assert "printed nothing" in prompts(world, "You are Breaker")[1].prompt
