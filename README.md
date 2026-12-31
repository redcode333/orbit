<p align="center">
  <img src="docs/images/banner.jpg" alt="Orbit, a self-evolving agent">
</p>

<h3 align="center">It tries things in a sealed computer before they reach yours.</h3>

<p align="center">
  <a href="https://orbit-live-caes3.sprites.app"><b>Try it live</b></a> ·
  <a href="docs/SETUP.md">Set up your own</a> ·
  <a href="docs/ARCHITECTURE.md">How it works</a> ·
  <a href="docs/SECURITY.md">Security</a>
</p>

![Hold two keys and circle a script; Orbit is listening](docs/images/circle.jpg)

You find a command online. Is it safe? Hold **Ctrl + Shift**, circle it and ask. Orbit runs it in a
computer made for that one question, with fake keys inside and no internet. It tells you what the
command tried to do, then deletes that computer.

It does the rest of its work the same way. Helpers build a program, another helper tries to break it,
and only what survives is kept. The next job starts from there.

**No account is needed to look.** The [live site](https://orbit-live-caes3.sprites.app) replays one real
job without using any AI, and lets you run a few small ones a day.

## What it does

| Ask | What happens |
| --- | --- |
| **"Is this okay to run?"** | It runs in a sealed copy. You hear which files and keys it opened, and who it tried to contact |
| **"Split this bill by who ate what"** | Orbit writes the rules, Builders write programs, the Breaker attacks them, and the best one answers |
| **"What is our average monthly sales?"** | It reads the sheets in your Box folder. Plain code does the sum, and it says which files it skipped |
| **"What should I add to my coding agent?"** | It finds up to three GitHub skills that fit, runs their scripts in sealed copies, and says what they did |
| **"Fix this line in my repo"** | It shows you the change and opens a pull request after your Yes. It never merges |
| **"What is the current rate for ...?"** | It searches, compares sources, and shows the link and the page's own words |
| **"Save this idea"** | It saves a note in your Box, after your Yes |
| **"Where is my idea about ...?"** | It finds the note by what you describe, and opens it |
| **Any question, spoken** | It answers under the bar at the top of the screen, and reads it aloud |

## Add helpers, and Sprites come with them

![Your team: one Scout, six Builders and three Breakers, with a sealed Sprite each](docs/images/team.jpg)

You start with one Scout, one Builder and one Breaker. Press **+** in the panel to add more, up to six of
each. Every Builder and Breaker works in a sealed Sprite of its own, so a bigger team means more Sprites,
all at once. Scouts only search, so they need none.

- **More Builders** try more ways of solving it, and plain code keeps the best one.
- **More Breakers** look for faults from more sides.
- Orbit uses only as many as the job needs. If every Sprite is busy, a job waits its turn.
- Each helper has its own model, effort and number of tries.
- When a helper is done, its Sprite is deleted. Only the golden one stays.

## From an idea to a tested answer

You are working, and an idea comes. These are real requests, run on the live site one after another:

1. **Say it.** *"Save this idea as a note: remind customers three days before their bill is due, and never
   on a weekend."* Press Yes, and it is a note in your Box.
2. **Ask for it later.** *"Where is my idea about reminding customers?"* It opens the note.
3. **See what others do.** *"How many days before a bill is due is it best to send a payment reminder?"* It
   searches the web and brings back what it found, with the sources.
4. **Have it built.** *"Write and test a program for my idea ..."* It is built and tested in sealed Sprites,
   and you get the answer and the program.

Say exactly what you mean in the last step. When the rule was loosely worded, the Breaker disagreed with the
Builder, and Orbit said it could not get it right instead of guessing.

## How it evolves

![Build, attack, keep, start ahead](docs/images/loop.jpg)

A program that passed every case is saved with its tests, and so is the lesson from what failed. A later
job finds them by meaning or by exact words, improves the program and tests it again. Orbit does not
rewrite its own code or train a model. [More on this](docs/ARCHITECTURE.md#how-it-evolves).

## How it fits together

![Your PC, Orbit on Fly, the connectors, and the sealed copies](docs/images/architecture.jpg)

| | Service | Its job in Orbit |
| --- | --- | --- |
| <img src="docs/images/logos/fly.svg" width="24" alt=""> | **Fly.io** | Orbit runs in a Sprite, a small computer. One golden Sprite is forked into sealed copies. Connectors hold the keys |
| <img src="docs/images/logos/gemini.svg" width="24" alt=""> | **Gemini** | Thinks, for Orbit and every helper. You choose the model and the effort |
| <img src="docs/images/logos/deepgram.svg" width="24" alt=""> | **Deepgram** | Turns speech into words, and answers into speech |
| <img src="docs/images/logos/pinecone.svg" width="22" alt=""> | **Pinecone** | Memory: one index, `orbit-memory`, searched by meaning and by exact words |
| <img src="docs/images/logos/box.svg" width="24" alt=""> | **Box** | Your files, notes and reports, in one folder |
| <img src="docs/images/logos/github.svg" width="24" alt=""> | **GitHub** | Skills to try, and pull requests |
| | **Tavily** | Web search |

### The golden Sprite

![Sealed copies forked from one golden Sprite, one for each Builder and Breaker](docs/images/forks.jpg)

The golden Sprite is built once with Python, Node, a browser and a
watcher, then sealed and saved. Each piece of risky work gets a fork. Before it is used, the fork must
try to reach the internet, name lookup, the Sprites API and the connectors, and fail. When the
work is done, the fork is deleted.
[Every step](docs/ARCHITECTURE.md#the-golden-sprite-and-its-copies).

## Get your own

It runs in your Fly account with your keys. You need [uv](https://docs.astral.sh/uv/),
[Git](https://git-scm.com), [flyctl](https://fly.io/docs/flyctl/install/), and a
[Gemini key](https://aistudio.google.com/apikey), which can be a free one.

1. **Get the code**

       git clone https://github.com/redcode333/orbit
       cd orbit
       uv sync
       fly auth signup      # or: fly auth login

2. **Add your keys to Fly, not to Orbit.** In the [Fly dashboard](https://fly.io/dashboard), open your
   organization, then **Connectors**. Add **Google Gemini**, and allow Sprites whose names start with
   `orbit-`. Pinecone, Deepgram, Box, GitHub and Tavily are added the same way when you want them.

3. **Let Orbit make sealed copies.** [Make one token](docs/SETUP.md#4-make-the-token-for-sealed-copies)
   and save it on your computer.

4. **Put it online**

       uv run python scripts/deploy.py
       uv run python scripts/deploy.py key      # copies your owner key

5. **On Windows, add the bar**

       uv run --managed-python --python 3.12 python -m desktop

   Paste your address and key once. From then on Orbit starts with Windows.

The [setup guide](docs/SETUP.md) has every step, each connector, and what to do if something goes wrong.

## Using it

| Do this | And Orbit |
| --- | --- |
| Tap **Ctrl + Shift**, then talk | Listens, and sends it when you stop |
| Hold **Ctrl + Shift**, talk and draw round something | Looks only at what is inside the line |
| Click the planet | Opens the panel, to watch the team work |
| Open a helper in the panel | Lets you set how many, which model and how hard it thinks |
| Press **Esc** | Throws it away, or stops talking |

## Where it stands

**Tried on the live site:** building and testing a program, web research, checking a pasted script, Box
averages, saving a note and finding it again, finding and testing skills, opening a pull request, memory, voice and circling.

**Built and tested, not yet tried from start to finish on the live site:** checking a PDF from Box (the
check itself was run in a real sealed copy), and saving results as an Excel file.

**Known limits**

- A free Gemini key has a small daily limit and can run out in the middle of a job.
- A passing result is only as good as the rules Orbit wrote. It shows them, so read them.
- Mail is only drafted. Orbit cannot send it.
- The adapters for Claude, OpenAI and OpenRouter are not tested live.
- The bar with Ctrl + Shift is for Windows. Other systems use the website.

**What could be worked on next**

- Sending mail and writing to Notion, each after a Yes
- The other AI companies, tested live
- A bar for macOS and Linux
- Talking to the team while a job is running
- Trying out database changes in a sealed copy

## Docs

| Guide | For |
| --- | --- |
| [Setup](docs/SETUP.md) | Your own Fly account, connectors, keys, deploy and the Windows app |
| [How it works](docs/ARCHITECTURE.md) | The team, the golden Sprite, memory, voice, Box and GitHub |
| [Security](docs/SECURITY.md) | What is kept apart, who can do what, and the limits |
| [API](docs/API.md) | Requests, job states and commands |
| [Working on Orbit](docs/DEVELOPING.md) | Where things are, tests and the rules the code keeps |

## Inspiration

- [HeyClicky](https://www.heyclicky.com): a helper that lives beside your cursor
- [Skydive](https://openai.com/index/meet-skydive/) by OpenAI: talk, and it works on your screen with you
- [Muse](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/) by Meta: a personal agent with
  a computer of its own

Orbit's own part is the sealed copy: it tries things somewhere safe first, then keeps only what passed.
It is not connected to any of them.

## Licence

[MIT](LICENSE). The fonts have [their own open licence](orbit/static/fonts/OFL.txt). Service names and logos
belong to their owners and are used only to say what Orbit works with.
