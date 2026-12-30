"""Run two jobs side by side over the real API and print the live event stream.

uv run python -m scripts.demo
"""

import asyncio
import secrets
import tempfile
from pathlib import Path

import httpx

from orbit.api import create_app
from orbit.config import load_limits
from orbit.engine import Engine
from orbit.models import Event
from tests.demo_team import HELPERS, Team
from tests.server import serving

ROOT = Path(__file__).parent.parent
JOBS = {"A": "slugify page titles", "B": "tidy up file names"}


def line(event: Event, job: str, tasks: dict[str, str]) -> str:
    data = event.data
    who = str(data.get("helper") or tasks.get(str(data.get("task")), ""))
    if event.kind == "finding_passed":
        detail = f"#{data['finding']} from {data['sender']} -> {who}: {data['text']}"
        who = "coordinator"
    elif event.kind == "finding_posted":
        detail = f"#{data['finding']} {data['type']}: {data['text']}"
    else:
        keys = ("state", "text", "request", "key", "summary", "why")
        detail = " | ".join(str(data[k]) for k in keys if data.get(k))
    return f"{event.id:>3}  {job}  {who:<11}  {event.kind:<17}  {detail}"


async def main() -> None:
    key = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory() as folder:
        engine = Engine(Path(folder) / "demo.db", Team(), HELPERS, load_limits(ROOT / "orbit.toml"))
        async with (
            serving(create_app(engine, key)) as url,
            httpx.AsyncClient(base_url=url, headers={"Authorization": f"Bearer {key}"}) as client,
        ):
            names: dict[str, str] = {}
            for name, request in JOBS.items():
                created = await client.post("/jobs", json={"request": request})
                names[created.raise_for_status().json()["id"]] = name
            try:
                async with asyncio.timeout(30):
                    await watch(client, names)
            finally:
                await engine.close()


async def watch(client: httpx.AsyncClient, names: dict[str, str]) -> None:
    """Print every event, answer the question and approve each finished job."""
    tasks: dict[str, str] = {}
    finished: set[str] = set()
    async with client.stream("GET", "/events", timeout=None) as response:
        async for text in response.aiter_lines():
            if not text.startswith("data: "):
                continue
            event = Event.model_validate_json(text[6:])
            if event.kind == "task_added":
                tasks[str(event.data["task"])] = str(event.data["helper"])
            print(line(event, names[event.job_id], tasks), flush=True)
            if event.kind == "question_asked":
                print("     you answer: yes, lower case")
                await client.post(f"/jobs/{event.job_id}/answer", json={"answer": "yes"})
            if event.data.get("state") == "waiting_for_you" and event.kind == "job_state":
                print(f"     you approve job {names[event.job_id]}")
                await client.post(f"/jobs/{event.job_id}/approve")
            if event.data.get("state") == "done" and event.kind == "job_state":
                finished.add(event.job_id)
                if len(finished) == len(names):
                    return


if __name__ == "__main__":
    asyncio.run(main())
