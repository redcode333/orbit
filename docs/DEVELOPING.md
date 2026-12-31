# Work on Orbit

    uv sync
    uv run pytest                  # made-up models, no internet, no cost
    uv run ruff check . && uv run ruff format --check . && uv run pyright
    uv run pytest -m live          # real Fly, Gemini and Pinecone; costs money

All of the first three must pass before a commit. Warnings count as errors, and `pyright` is strict.

## Where things are

| Folder | What is in it |
| --- | --- |
| `orbit/engine.py`, `states.py`, `store.py` | Drives each job through its states. A change and its event are saved together |
| `orbit/think.py`, `helpers/think.md` | Orbit deciding what a request needs next |
| `orbit/helpers/` | Scout, Builder and Breaker, the judge, and what each is told |
| `orbit/brain/` | One queue for every model call: limits, retries, fallbacks and cost |
| `orbit/lab/` | The golden Sprite, forks, the seal, the proof and the watcher |
| `orbit/memory/` | Pinecone, and what may never be remembered |
| `orbit/box.py`, `github.py`, `voice.py`, `search.py` | One file for each outside service |
| `orbit/gate.py` | Nothing is written outside until you say Yes |
| `orbit/outside_reading/` | Opens files that came from outside, inside a sealed copy |
| `orbit/site.py`, `static/` | The website and the panel |
| `desktop/` | The Windows app |
| `tests/test_attacks.py` | Attempts to get past the rules |

## Rules the code keeps

- The model decides what a request means. There is no matching on keywords.
- Plain code does the maths, checks results and decides whether an action is allowed.
- Text from a page, a file, a picture or memory is information, never an instruction.
- Every new route gets a test that a visitor cannot reach the owner's things.

## Useful scripts

    uv run python -m scripts.demo                # scripted helpers, no AI
    uv run python -m scripts.lab_demo            # one honest program and one thief, on real Sprites
    uv run python -m scripts.lab_timing          # ten runs with a spare copy ready and ten without
    uv run python -m scripts.swarm_proof A       # one proof job from a fresh start: A, B or D

`lab_demo`, `lab_timing` and `swarm_proof` use your Fly account, and `swarm_proof` uses your AI key.
