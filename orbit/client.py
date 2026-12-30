"""Send a job to a running Orbit and print what happens to it."""

from collections.abc import Awaitable, Callable

import httpx

from orbit.models import Event, JobView
from orbit.say import in_words
from orbit.states import FINISHED_JOBS, JobState

# Nothing more happens to a job in one of these until the owner does something.
RESTING = FINISHED_JOBS | {JobState.WAITING_FOR_YOU}


async def ask(
    url: str,
    key: str,
    request: str,
    show: Callable[[str], None],
    reply: Callable[[], Awaitable[str | None]] | None = None,
) -> JobState:
    """`reply` is asked for an answer when Orbit has a question. None leaves it open."""
    headers = {"Authorization": f"Bearer {key}"}
    # The stream can be quiet for a while, so reading has no time limit.
    timeout = httpx.Timeout(30, read=None)
    async with httpx.AsyncClient(base_url=url, headers=headers, timeout=timeout) as client:
        created = await client.post("/jobs", json={"request": request})
        created.raise_for_status()
        job_id = JobView.model_validate(created.json()).id
        async with client.stream("GET", "/events") as stream:
            stream.raise_for_status()
            async for line in stream.aiter_lines():
                if not line.startswith("data: "):
                    continue
                event = Event.model_validate_json(line.removeprefix("data: "))
                if event.job_id != job_id:
                    continue
                show(in_words(event))
                if event.kind == "question_asked":
                    text = await reply() if reply else None
                    if not text:
                        return JobState.QUESTION
                    task = event.data.get("task")
                    body = {"answer": text, "task_id": task}
                    (await client.post(f"/jobs/{job_id}/answer", json=body)).raise_for_status()
                if event.kind == "job_state" and event.data["state"] in RESTING:
                    return JobState(str(event.data["state"]))
    raise ConnectionError("Orbit closed the stream before the job ended")
