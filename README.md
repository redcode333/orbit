# Orbit

A personal helper that takes a request, sends a small team of AI helpers, tests their work and asks
before keeping anything.

This repository holds step 1 of 7: the engine.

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

## What is not built

- No AI. The only helpers and coordinator are scripted ones under `tests/`.
- No sealed copies of the computer, so nothing is tested in isolation yet.
- No memory, no screen, no deployment.
- No server command. `create_app` in `orbit/api.py` needs helpers and a coordinator, and only the
  scripted ones exist.

## Run it

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

    uv sync
    uv run python -m scripts.demo     # two jobs side by side, with the live event stream
    uv run pytest
    uv run ruff check . && uv run ruff format --check . && uv run pyright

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
