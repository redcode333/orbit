from pathlib import Path

from orbit.api import create_app
from orbit.client import ask
from orbit.config import Limits
from orbit.engine import Engine
from orbit.interfaces import Tools
from orbit.models import Done, Outcome, Question, Role, Task
from orbit.states import JobState

from .scripted import Scripted, make_engine, one_round, spec
from .server import serving

KEY = "owner-key-for-tests-only"


async def test_ask_sends_a_job_and_prints_it_until_it_needs_the_owner(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "o.db", one_round(spec("a", Role.BUILDER)))
    other = engine.submit("someone else's job")
    said: list[str] = []
    async with serving(create_app(engine, KEY)) as url:
        state = await ask(url, KEY, "split the bill", said.append)
    assert state == JobState.WAITING_FOR_YOU
    assert said[0] == "Orbit: job received: split the bill"
    assert "Builder: task added" in said
    assert said[-1].startswith("Orbit: job is now waiting for you")
    assert not any("someone else" in line for line in said)
    assert engine.job(other.id)
    await engine.close()


async def test_a_question_is_answered_and_the_job_goes_on(tmp_path: Path) -> None:
    async def asks_once(task: Task, notes: object, tools: Tools) -> Outcome:
        return Done(result="ok") if task.answers else Question(text="pounds or dollars?")

    helpers = {role: Scripted(asks_once) for role in Role}
    engine = Engine(tmp_path / "o.db", one_round(spec("a", Role.BUILDER)), helpers, Limits())
    said: list[str] = []

    async def reply() -> str:
        return "pounds"

    async with serving(create_app(engine, KEY)) as url:
        state = await ask(url, KEY, "split", said.append, reply)
    assert state == JobState.WAITING_FOR_YOU
    assert any("you answered: pounds" in line for line in said)
    await engine.close()
