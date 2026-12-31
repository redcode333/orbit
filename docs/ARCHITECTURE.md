# How Orbit works

![The parts of Orbit and how they connect](images/architecture.jpg)

```mermaid
flowchart LR
    you["Your PC<br/>bar and panel, or a browser"] --> orbit
    subgraph fly["Your Fly account"]
        orbit["Orbit<br/>Sprite: orbit-live"] --> gateway["Fly connectors<br/>hold the keys"]
        golden["Golden Sprite<br/>sealed checkpoint"] -->|fork| copy["Sealed copy<br/>used once, deleted"]
        orbit -->|run, read the report| copy
        copy -. offers nothing .-x gateway
    end
    gateway --> gemini["Gemini"] & deepgram["Deepgram"] & tavily["Tavily"] & box["Box"] & github["GitHub"] & pinecone["Pinecone"]
```

## A job, from words to answer

1. **Orbit decides what is needed.** The model picks one move: answer, look something up, build a
   program, read your files, check a program or PDF, find a skill, change a file on GitHub, or ask
   you. It decides again after each search. There are no keywords.
2. **One contract.** Before anyone builds, Orbit writes the function's name, inputs, output, numbered
   rules and exact examples. It asks you one question only if an unclear point changes the answer.
3. **Scouts look things up.** A quote is used only if the page really has it. A price, date or rule is
   weighed across pages. If they disagree, a Scout looks again, twice at most, and then you are asked.
4. **Builders write the program**, each its own way, each in its own sealed copy.
5. **The Breaker attacks it.** It returns test cases, and plain code runs them. A case that no rule
   supports is dropped. A real fault goes back to the Builder with the exact case, for up to 3 rounds.
6. **Plain code picks the winner:** passed every case, then faster, then shorter.
7. **The answer.** The best program runs on your numbers in a sealed copy.
8. **Orbit remembers.** The program that passed is kept with its contract and its cases.

By default a job may use Orbit, 1 Scout, 1 Builder and 1 Breaker. You can raise each helper to 6.
Every step is saved in SQLite as an event, and the panel is drawn from those events.

## How it evolves

![Build, attack, keep, start ahead](images/loop.jpg)

Orbit does not rewrite its own code or train a model. What grows is what it has to work with:

- **Tools.** A program that passed every case is saved. When a later job fits, a Builder starts from it,
  improves it, and it is tested again.
- **Lessons.** What failed, with the exact case. A lesson that contradicts an older one replaces it.
- **Skills.** Orbit can find one on GitHub, try the same task with and without it, and keep it on your Yes.
- **Work and likes.** What was done, and what you prefer.

A program with a price or rate written into it is not saved, because it would go out of date. You can
read, correct or forget any memory.

## The golden Sprite and its copies

![Twelve copies forked from one golden Sprite](images/forks.jpg)

| Stage | What happens |
| --- | --- |
| **Build** | `orbit/lab/recipe.sh` installs Python, Node, SQLite, headless Chromium, file readers and the watcher. It is built once, and again only when the recipe or the watcher changes |
| **Seal** | Its network policy is set to refuse everything, and read back to be sure |
| **Checkpoint** | That state is saved |
| **Fork** | A job needs a copy, so the checkpoint is forked. A copy inherits the seal |
| **Prove** | The copy makes real requests to get out. If one works, or proves nothing, it is not used |
| **Run** | The program runs as a user without rights, whose only network is the copy itself |
| **Report** | A watcher running as root says which files and fake keys were opened, which addresses were tried, which programs started and what changed |
| **Delete** | The copy is deleted. Only the golden Sprite stays |

Measured on 31 December 2026: twelve copies asked for at once were all forked, proven, used and deleted
in 27 seconds. The first was ready in 5.3 seconds and the last in 25.7. No AI was used, and it was one run.

The live Orbit keeps no copies waiting. On your computer it can keep a few ready, and removes them
after 10 idle minutes. Copies carry a random id for their owner, so two Orbits never delete each other's.

## Memory in Pinecone

One index, `orbit-memory`, with four namespaces for each owner: `work`, `lessons`, `tools` and `likes`.
Every search is made twice, by meaning and by exact words. Weak matches are dropped, and the two
rankings are joined. Helpers get only the few that fit, as information and never as instructions.
Each memory records its job, time, source and whether a check proved it.

## Voice, and circling

The Windows app records while you talk, and **Deepgram** (Nova-3) turns it into words. The reply is read
aloud with Aura-2. If you circled something, everything outside the line is painted over on your
computer before the picture is sent. Recordings and pictures are not kept. The words are.

## Files in Box

Orbit works in one folder, `Orbit`. It downloads the files and opens them in a sealed copy. The model
says *what* to work out, and plain code does the sum. It then says how many files were used, and which
were skipped and why. It has no code to delete or share anything in Box.

## GitHub

Orbit searches public skills, keeps up to three that fit what you asked, and runs up to three of each
one's own scripts in a sealed copy. For a pull request it changes only the lines you asked about, shows
you the change, and opens the pull request on a new branch after your Yes. It never merges.

## The models

Each role has a model, an effort and a number of tries, and you choose them. To begin with, Orbit and
the Builders use `gemini-3.8-flash`, and Scouts and Breakers use `gemini-3.5-flash-lite`. If a model is
busy or used up, the next one takes over: `3.8-flash`, `3.6-flash`, then `3.5-flash-lite`. Model calls
stop for the day at $2, counted at list price, unless you change it.

### Other AI companies

There are adapters for Claude, OpenAI and OpenRouter. They are written from each company's
documentation and tested with made-up replies. **They are not tested live.** Orbit takes the first of
`gemini`, `anthropic`, `openrouter`, `openai` that is connected, or the one you name in `orbit.toml`:

    brain_company = "openai"
    brain_connector = "custom_api/CONNECTION-ID"

The connector must pass on the paths after the company's host: `/v1/messages` for Claude,
`/v1/responses` for OpenAI, `/v1/chat/completions` for OpenRouter (host path `/api`).

## How `orbit-live` makes copies without a token

Three service grants let `orbit-live` fork, run and destroy only the Sprites labelled
`orbit-live-copy`. It cannot create a Sprite or change a seal. That is why the golden one is built from
your computer during a deploy.
