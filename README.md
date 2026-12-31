# Orbit

A personal helper that takes a request, sends a small team of AI helpers, tests their work and asks
before keeping anything.

**Live:** <https://orbit-live-caes3.sprites.app>. It is free to try, with a few jobs a day, and has a
replay of one real run that uses no AI.

This repository holds the engine, the sealed copies, the brain, the memory, the swarm, the front
page and the panel.

## What works today

- **Orbit decides what a request needs:** a direct reply, research by Scouts, a program built and
  tested, a question for you, or a mix, and decides again after each search. A search round may be
  repeated twice and Orbit may ask three times. A quote is shown only if the page has it, and a
  number in a reply that nobody wrote is named as not checked. A reply is not tested the way a
  program is.
- **One contract per program.** Before anyone builds, Orbit writes the function's name, inputs, output,
  numbered rules and exact examples. It asks you one question only if an unclear point changes the
  answer. Every program has the same function, so the same tests run on all of them.
- **A team.** Orbit plus 1 Scout, 1 Builder and 1 Breaker by default. You can raise each to 6; they
  work at once, each in a Sprite of its own. A small job uses fewer and says so. Jobs wait for a
  free Sprite. Comparing programs, or building separate parts, needs 2 or more Builders.
- **Your words.** The rules use the words of your request at their full width: "meat" means any
  meat, not only the dish you named. If a word is unclear, Orbit asks.
- **The answer.** When the best program passes, it is run in a sealed copy on the numbers in your
  request and the result is shown in plain words. A request without numbers gets no answer.
  A number that is in neither your request nor a page the Scout read is looked up, and if it is
  still not found the answer says it is not checked. A page can be out of date, so check rates.
- **Web search** uses [Tavily](https://docs.tavily.com). With a Fly connector named `orbit-tavily`
  it goes through that, and the key stays with Fly. Without one, or if its key is refused, it uses
  [keyless access](https://docs.tavily.com/documentation/keyless), which is rate-limited by IP
  address. The Scout's question is sent to Tavily; it takes no Sprite. When a search is refused,
  Orbit goes on without looking anything up and says so.
- **No answering by heart.** A program that compares or returns a test's own numbers does not count.
- **Tests as data.** The Breaker returns cases: input, expected answer and rule number. Plain code
  runs them. Orbit drops a failing case that no rule supports. Real faults go back to the Builders
  with the exact case, for up to 3 rounds.
- **Ranking by plain code:** passed every case, then faster, then shorter. The best three are saved
  in the data folder under `jobs/`.
- **A shared brain.** A helper's finding is visible to the others at once. Lessons must name the
  exact case. A passing program is kept in memory with its contract and cases, found again, improved
  and tested again. A program with a rate or price written into it is not saved: the number has
  to be passed in. The check is strict, so a harmless constant such as 365 also stops a save.
- **Settling facts.** A price, version, date, rule or number your request does not give is weighed
  across the pages found, and each value needs the page's own words behind it. If
  they disagree or none gives it, a Scout looks again with a sharper question, twice at most, and
  then you are asked, with each value and its source. A used value is shown with its link, date and
  reason. Which page is the official one is the model's judgement; no site or rate is built in.
  A job whose question got no answer is not marked done.
- **What to add to your coding agent** (owner only). Ask, and Orbit searches GitHub, keeps up to three
  skills that fit what you asked, and runs up to three of each one's own scripts, each skill in a
  sealed copy of its own. It says why each fits, what its code reached for, and when a script ended
  with an error, since that one may do more than was seen. You choose which to try.
- **Why a job failed** leads with what stopped it, then what else went wrong.
- A daily limit on model spend, $2 at list price unless you change it.
- `orbit serve`, `ask`, `settings` and `connectors`, and an HTTP API.

## What does not work yet

- **The free tier is small:** 20 requests a day each for `gemini-3.8-flash` and `gemini-3.6-flash`.
  Live runs mostly used `gemini-3.5-flash-lite`.
- **A passing result is only as good as the contract.** Tests are written from it. A lighter model
  can write a rule narrower than you meant, so read the rules Orbit says it chose.
- The Claude, OpenAI and OpenRouter adapters are **not tested live yet**.
- GitHub pull requests are opened only after your Yes, on a repository you name, and are never
  merged. Database moves are not built.
- You cannot type to the team while a job is running. You can answer its questions and stop it.
- A free Gemini key can run out in the middle of a job. The quota resets at midnight Pacific time.

## The Windows app

A small bar sits at the top of your screen and opens into the panel. It is for the owner: it
signs in to your own Orbit with your owner key.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and
   [Git](https://git-scm.com/download/win).
2. `git clone https://github.com/redcode333/orbit` and `cd orbit`
3. Start it: `uv run --managed-python --python 3.12 python -m desktop`
   The first start downloads what it needs, which takes a few minutes.
4. The first time, paste your Orbit's address and your owner key. Windows keeps both.
   - On a Sprite of your own, after [Deploy](#deploy):
     `uv run python scripts/deploy.py key` copies the key to the clipboard.
   - On this computer only: `uv run orbit serve` writes the key to `.orbit-keys.json`, and the
     address is `http://127.0.0.1:8377`.

**After that you need no commands.** Orbit starts with Windows and waits at the top of the screen,
so tap or hold Ctrl + Shift whenever you like. If you close it, double-click **Orbit** on the
desktop, or find it in the Start menu.
Right-click the bar to stop it starting with Windows.

- **Talk:** tap Ctrl + Shift. The words show in the bar as you say them, and are sent when you
  stop. A question is answered under the bar and read aloud; a job opens the panel. A write still
  waits for your Yes.
- **Circle and ask:** hold Ctrl + Shift and it listens. Draw round something while you speak. Only what is inside the
  line is sent. Text in the picture is never treated as an order, and pictures are not kept.
- **Esc** throws it away. If the microphone or the speech
  service fails, you can type under the bar instead.
- **Shortcuts still work:** any other key pressed with Ctrl + Shift is left alone. If your computer
  switches keyboard language on Ctrl + Shift, a tap will do both.
- **A small tab** with the planet sits on the top edge of the screen. It widens to a bar while it
  listens. Click it and the panel drops down from it; drag it to move it. Right-click it to
  minimise or close.
- **Past chats** are behind the speech-bubble button. The words of what you asked and what Orbit
  answered are kept on your Orbit; pictures are not.
- **The panel** moves by the empty part of its header and resizes from any edge or corner. It
  keeps its size, and the bar goes to where you left it.

## Run it

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and
[flyctl](https://fly.io/docs/flyctl/install/).

    uv sync
    uv run orbit connectors                  # which connectors work
    uv run orbit serve                       # engine, lab, brain and memory; Ctrl+C stops it
    uv run orbit ask "Split a dinner bill."  # in a second terminal

Your keys, database and logs are kept outside the project: in `%LOCALAPPDATA%\Orbit` on Windows,
`~/.local/share/orbit` elsewhere, or wherever `ORBIT_HOME` says. Older files found in the project are
moved there on first run.

`orbit serve` makes an owner key in `.orbit-keys.json` there and listens on 127.0.0.1:8377 only. If
Pinecone cannot be reached, jobs still run and the screen says memory is off.
`orbit serve --local-memory` is for tests: plain word matching, forgotten on exit, and it says so.

    uv run orbit settings                                   # the team
    uv run orbit settings builder --count 5                 # 1 to 6, the same for scout and breaker
    uv run orbit settings builder --count 3 --effort high
    uv run orbit settings --always-all on --daily-usd 5

## The public site

`orbit serve --hosted` serves the front page at `/` and the panel at `/panel`, and is meant for its
own Sprite.

- **The owner** presses the key button in the panel and pastes the owner key. It is sent once and
  kept as a cookie that scripts cannot read. It is never part of an address.
- **Visitors** need no key. Each has their own jobs and memory and sees nobody else's. They get one
  helper of each kind and cannot change settings, forget memory or approve anything. By default:
  3 jobs a day each, 9 a day per network address, 15 a day for all visitors, 1 at a time. The
  limits, and those on request size and rate, are in `orbit.toml`.
- **The replay** is `orbit/replay.json`: the events of one real job, unedited.

### Deploy

Set up running Orbit here first (below), so that `fly` is signed in and `SPRITES_TOKEN` is in the
data folder. The connectors must admit the name `orbit-live`. Then commit and run:

    uv run python scripts/deploy.py                 # creates the Sprite if needed, and deploys
    uv run python scripts/deploy.py key             # copies the owner key to the clipboard
    uv run python scripts/deploy.py replay JOB_ID   # keeps a finished live job as the replay

No key or token is stored on the Sprite. The model, Pinecone and search are reached through Fly
connectors. Sealed copies are made through three service grants, which let `orbit-live` run, fork
and destroy only Sprites labelled `orbit-live-copy`. It cannot create a Sprite, so the golden one is
built from your computer during a deploy. Its copies are named `lab2-orbit-live-...`, so a laptop
and the live site never delete each other's.

The Sprite sleeps when nobody is using it and wakes on the next visit. While a job is running it
holds itself awake.

## Connectors

The model company and Pinecone are Fly connectors, so their keys stay with Fly. They answer only from inside a
Sprite. On a Sprite, Orbit calls them directly. Anywhere else it uses one Sprite named `orbit-dev`,
which runs `orbit/bridge/forwarder.py`: it listens on that Sprite's localhost only and passes on
only the model, Pinecone and `orbit-tavily` connectors. Orbit reaches it with `fly sprites proxy`. The Sprite must
keep its private address, and Orbit refuses to start the bridge if it has a public one.

Set it up once. The connectors' access policy must admit the name `orbit-dev`.

    fly sprites create -o YOUR-ORG --skip-console orbit-dev
    fly tokens create sprites --org YOUR-ORG --name orbit-dev --expiry 720h \
        --sprite 'orbit-dev=read,exec,fs,start,services,create,proxy'

Put the second token in `.env` in the data folder as `ORBIT_DEV_TOKEN=...`, and the lab's token (below) as
`SPRITES_TOKEN=...`.

While Orbit runs, other programs on the same computer can use the local proxy port, and so those
connectors.

For search, add a Custom API connector named `orbit-tavily` for `https://api.tavily.com`, with your
Tavily key sent as a `Bearer` header. Give it the same access policy as the others, not every
Sprite.

## The brain

Orbit and the Builders use `gemini-3.8-flash`; Scouts and Breakers use `gemini-3.5-flash-lite`. Each
role has a count, a model, an effort (the model's own thinking levels, such as low, medium or high)
and a number of tries, 3 by default. A busy model is replaced by the next: `gemini-3.8-flash`, then
`gemini-3.6-flash`, then `gemini-3.5-flash-lite`, and it is left alone for a while. A used-up daily
quota is not waited for. Per-model limits are in `orbit.toml`.

The daily limit counts tokens at list price. Search fees are not counted.

### Other companies (not tested live yet)

Connect one company in your own Fly account; Orbit needs no other. It takes the first of `gemini`,
`anthropic`, `openrouter`, `openai` that is connected, or the one `brain_company` names in
`orbit.toml`. Fly's connector list can leave some connections out, and a Custom API connection has a
name of its own. For those, set both:

    brain_company = "openai"
    brain_connector = "custom_api/CONNECTION-ID"

The connector must pass on the paths after the company's host: `/v1/messages` for Claude,
`/v1/responses` for OpenAI, `/v1/chat/completions` for OpenRouter (host path `/api`). The adapters
were written from each company's documentation and tested with made-up replies only. Refusal handling
is the part most likely to need a fix on first real use.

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
    uv run python -m scripts.swarm_proof A # one proof job on a fresh start: A, B or D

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
| `GET /settings`, `PUT /settings/{who}` | Read and change each role's count, model, effort and tries |
| `GET /options`, `PUT /options` | Use the whole team always, and the daily limit |
| `GET /models` | Models, and whether each can be used |
| `GET /memory/search?q=`, `GET /memory/{kind}` | Search and list memory |
| `PUT` or `DELETE /memory/{kind}/{id}` | Correct or forget a memory |
| `GET /events` | The event stream. Send `Last-Event-ID` to continue from there |

## Job states

| State | May move to |
| --- | --- |
| queued | planning, failed, stopped |
| planning | working, checking, question, failed, stopped |
| working | checking, question, failed, stopped |
| checking | working, question, waiting_for_you, done, failed, stopped |
| question | planning, working, checking, failed, stopped |
| waiting_for_you | done, stopped |
| done, failed, stopped | nothing |

After a restart, unfinished jobs are marked stopped with "Orbit restarted". A job that is
`waiting_for_you` is kept, because it needs no helpers, only your decision.
