# Orbit

A personal helper that takes a request, sends a small team of AI helpers, tests their work and asks
before keeping anything.

This repository holds steps 1 to 3 of 7: the engine, the sealed copies, the brain and the memory.

## What works today

- Jobs with a fixed table of allowed state changes, tasks with dependencies, stop, questions,
  approve and reject, and every change saved with an event in one SQLite transaction.
- Three helpers on Gemini. Scout searches the web and returns facts with links. Builder writes a
  small Python program and its checks, runs them in a sealed copy and fixes them. Breaker gets the
  request, the program and its output, never Builder's reasoning, and attacks it in another copy.
  Plain code reads exit codes to decide what passed.
- A simple coordinator: Scout if facts are needed, then Builder, then Breaker.
- One queue for every model call, with per-model limits, retries, a lighter model when the usual
  one is busy, a token limit per job and a record of each call.
- Long-term memory on Pinecone, searched by meaning and by exact words.
- `orbit serve`, `orbit ask` and `orbit connectors`, and an HTTP API.

## What does not work yet

- Scout's web search: Google answered "quota exceeded" for every model on the account used here.
- A program the Breaker breaks is not sent back to Builder. The job fails. That is step 4.
- No screen and no deployment. Visitors have separate memory in the code but no way in yet.

## Run it

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and
[flyctl](https://fly.io/docs/flyctl/install/).

    uv sync
    uv run orbit connectors                  # which connectors work
    uv run orbit serve                       # engine, lab, brain and memory; Ctrl+C stops it
    uv run orbit ask "Split a dinner bill."  # in a second terminal

`orbit serve` makes an owner key in `.orbit-keys.json` and listens on 127.0.0.1:8377 only. If
Pinecone cannot be reached, jobs still run and the screen says memory is off.
`orbit serve --local-memory` is for tests: plain word matching, forgotten on exit, and it says so.

## Connectors

Gemini and Pinecone are Fly connectors, so their keys stay with Fly. They answer only from inside a
Sprite. On a Sprite, Orbit calls them directly. Anywhere else it uses one Sprite named `orbit-dev`,
which runs `orbit/bridge/forwarder.py`: it listens on that Sprite's localhost only and passes on
only the Gemini and Pinecone connectors. Orbit reaches it with `fly sprites proxy`. The Sprite must
keep its private address, and Orbit refuses to start the bridge if it has a public one.

Set it up once. The connectors' access policy must admit the name `orbit-dev`.

    fly sprites create -o YOUR-ORG --skip-console orbit-dev
    fly tokens create sprites --org YOUR-ORG --name orbit-dev --expiry 720h \
        --sprite 'orbit-dev=read,exec,fs,start,services,create,proxy'

Put the second token in `.env` as `ORBIT_DEV_TOKEN=...`, and the lab's token (below) as
`SPRITES_TOKEN=...`.

While Orbit runs, other programs on the same computer can use the local proxy port, and so the two
connectors.

## The brain

Orbit and Builder use `gemini-3.8-flash`; Scout and Breaker use `gemini-3.5-flash-lite`. Each role
has a model and an effort, saved in SQLite: Quick, Careful or Deep set the thinking level to low,
medium or high and the most tries to 1, 3 or 5. A model that is busy or does not answer is swapped
for the lighter one, and the events say so. An answer in the wrong shape is asked for once more.

The connector passes on Gemini's `generateContent` but not its Interactions API.

## Memory

Each owner has four namespaces in the index `orbit-memory`: work, lessons, tools and likes.
Each memory records its text, job, time, source and whether a passed check proved it. Helpers get
only the few that fit, as data and never as instructions. A new lesson that contradicts an old one
replaces it and keeps a link. Text that looks like a key, password or token is refused. Forgetting
deletes the record from Pinecone. The search for secrets is by pattern, so it can miss one.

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
- Fake keys are planted in files and in environment variables. A program that changes one in a way
  the watcher does not undo before using it goes unnoticed.
- Debuggers and anything else that needs to trace a process do not work inside a copy.
- Only what is in the recipe is installed. A program cannot download packages.

Copies cost money. Spares stay awake while Orbit runs and are deleted when it closes. If Orbit is
killed, its copies stay on the account until the next start removes them.

Copies carry a random owner id from the database, so two computers do not delete each other's.
Spares are removed after 10 idle minutes.

## Tests

    uv run pytest                  # fake models, no internet
    uv run ruff check . && uv run ruff format --check . && uv run pyright
    uv run pytest -m live          # real Fly, Gemini and Pinecone; costs money
    uv run python -m scripts.brain_proof   # two jobs with a restart between them

The lab needs a token limited to names that start with `lab2-orbit-`:

    fly tokens create sprites --org YOUR-ORG --name lab2-orbit --expiry 720h \
        --name-prefix lab2-orbit- \
        --sprite '*=read,create,start,exec,fs,checkpoint,fork,destroy,update'

    uv run python -m scripts.demo        # scripted helpers, no AI
    uv run python -m scripts.lab_demo    # one honest program and one thief
    uv run python -m scripts.lab_timing  # ten runs with a spare and ten without

## API

Every request needs the header `Authorization: Bearer <owner key>`.

| Request | What it does |
| --- | --- |
| `POST /jobs` with `{"request": "..."}` | Start a job |
| `GET /jobs` | List jobs, without their tasks and findings |
| `GET /jobs/{id}` | One job with its tasks and findings |
| `POST /jobs/{id}/answer` with `{"answer": "...", "task_id": "..."}` | Answer a question. `task_id` is only needed when several are open |
| `POST /jobs/{id}/approve`, `/reject`, `/stop` | `changed` is false if there was nothing to do |
| `GET /settings`, `PUT /settings/{who}` | Read and change each role's model and effort |
| `GET /models` | Models, and whether each can be used |
| `GET /memory/search?q=`, `GET /memory/{kind}` | Search and list memory |
| `PUT` or `DELETE /memory/{kind}/{id}` | Correct or forget a memory |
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
