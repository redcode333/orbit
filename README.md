# Orbit

A personal helper that takes a request, sends a small team of AI helpers, tests their work and asks
before keeping anything.

This repository holds steps 1 and 2 of 7: the engine and the sealed copies.

## What works today

- Jobs with a fixed table of allowed state changes.
- Tasks for three helpers (scout, builder, breaker) with dependencies. Ready tasks run at once.
- A helper interface and a coordinator interface.
- An add-only board of findings. Only the coordinator passes a finding to a helper, and each
  handover is recorded.
- Shared limits on running helpers, time per task and steps per task, set in `orbit.toml`.
- Stop, questions and answers, approve and reject.
- Every change saved with an event in one SQLite transaction, streamed with server-sent events.
- An HTTP API protected by an owner key.
- One engine per database. A second one is refused.
- Sealed copies on Fly Sprites, described below. Builder and Breaker can open them, Scout cannot.

## What is not built

- No AI. The only helpers and coordinator are scripted ones under `tests/`.
- No memory, no screen, no deployment.
- No server command. `create_app` in `orbit/api.py` needs helpers and a coordinator, and only the
  scripted ones exist.

## Sealed copies

A golden Sprite is built from `orbit/lab/recipe.sh` (Python, Node, SQLite, headless Chromium), sealed
and checkpointed. Every copy is a fork of it, used once and deleted.

Before a program may run, the copy must prove with real requests that it cannot reach the internet,
DNS or the Sprites API, and that the connector gateway offers it nothing. The program then runs as an
unprivileged user with loopback as its only network, so it cannot reach the gateway at all.

A watcher running as root reports the exit code, output, time, which fake keys were opened, which
connections were tried, which programs started and which files changed. It learns this from the
kernel, not from the program's text.

    async with lab.copy(job_id, "try the patch") as copy:
        await copy.put({"main.py": code})
        report = await copy.run("python3 main.py", 30)

Limits of what the watcher proves:

- It reports what a program did in that one run. A program can detect that it is traced and behave.
- Only three fake keys are planted, in files. There are none in environment variables.
- Debuggers and anything else that needs to trace a process do not work inside a copy.
- Only what is in the recipe is installed. A program cannot download packages.

Copies cost money. Spares stay awake while Orbit runs and are deleted when it closes. If Orbit is
killed, its copies stay on the account until the next start removes them.

Run only one Orbit per Fly organization: a second one on another computer would delete the first
one's copies as leftovers.

## Run it

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

    uv sync
    uv run python -m scripts.demo     # two jobs side by side, with the live event stream
    uv run pytest
    uv run ruff check . && uv run ruff format --check . && uv run pyright

For real Sprites, put a token in `.env` as `SPRITES_TOKEN=...`. These use your Fly account and cost
money. Make the token with `fly`, limited to names that start with `lab2-orbit-`:

    fly tokens create sprites --org YOUR-ORG --name lab2-orbit --expiry 720h \
        --name-prefix lab2-orbit- \
        --sprite '*=read,create,start,exec,fs,checkpoint,fork,destroy,update'

    uv run python -m scripts.lab_demo      # one honest program and one thief
    uv run python -m scripts.lab_timing    # ten runs with a spare and ten without
    uv run pytest -m live                  # the live tests

## API

Every request needs the header `Authorization: Bearer <owner key>`.

| Request | What it does |
| --- | --- |
| `POST /jobs` with `{"request": "..."}` | Start a job |
| `GET /jobs` | List jobs, without their tasks and findings |
| `GET /jobs/{id}` | One job with its tasks and findings |
| `POST /jobs/{id}/answer` with `{"answer": "...", "task_id": "..."}` | Answer a question. `task_id` is only needed when several are open |
| `POST /jobs/{id}/approve`, `/reject`, `/stop` | `changed` is false if there was nothing to do |
| `GET /events` | The event stream. Send `Last-Event-ID` to continue from there |

## Job states

| State | May move to |
| --- | --- |
| queued | planning, failed, stopped |
| planning | working, checking, failed, stopped |
| working | checking, question, failed, stopped |
| checking | working, waiting_for_you, done, failed, stopped |
| question | working, failed, stopped |
| waiting_for_you | done, stopped |
| done, failed, stopped | nothing |

After a restart, unfinished jobs are marked stopped with "Orbit restarted". A job that is
`waiting_for_you` is kept, because it needs no helpers, only your decision.
