from pathlib import Path

from orbit.api import create_app
from orbit.client import ask
from orbit.models import Role
from orbit.states import JobState

from .scripted import make_engine, one_round, spec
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
