# Set up your own Orbit

Orbit runs in **your** Fly account, with **your** keys. Nothing goes through anyone else's server.
Only two things are required: a Fly account and a key for one AI company. Add the rest when you want
what they do.

| Step | What you get | Needed? |
| --- | --- | --- |
| [1. Tools](#1-install-the-tools) | `uv`, `git` and `fly` on your computer | Yes |
| [2. Fly](#2-make-a-fly-account) | The account your Sprites live in | Yes |
| [3. Connectors](#3-add-the-connectors) | Orbit can think, and more if you like | Gemini only |
| [4. Token](#4-make-the-token-for-sealed-copies) | Orbit can make sealed copies | Yes |
| [5. Deploy](#5-put-it-online) | Your Orbit at an address of its own | Yes, or [run it locally](#run-it-on-your-computer-only) |
| [6. Windows app](#6-install-the-windows-app) | Talk and circle with Ctrl + Shift | If you use Windows |

## 1. Install the tools

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches Python for you
- [Git](https://git-scm.com/downloads)
- [flyctl](https://fly.io/docs/flyctl/install/), the `fly` command

Then get the code:

    git clone https://github.com/redcode333/orbit
    cd orbit
    uv sync

## 2. Make a Fly account

    fly auth signup      # or `fly auth login` if you have one

A **Sprite** is a small Linux computer on Fly. It sleeps when idle and wakes when it is needed.
Orbit lives in one, and makes sealed copies of another for work it does not trust. Orbit needs
Sprites 2. Copies cost money while they run, so look at Fly's prices, and set a spend limit there if
you want one.

If you belong to more than one organization, say which one to use for the rest of this guide:

    export FLY_ORG=your-org              # macOS, Linux, Git Bash
    $env:FLY_ORG = "your-org"            # PowerShell

## 3. Add the connectors

A **connector** is a door Fly keeps for you. You give your key to Fly once. A Sprite you allow can
then use the service, and never sees the key. Orbit holds no service key at all.

In the [Fly dashboard](https://fly.io/dashboard), open your organization, then **Connectors**, then
**Add connection**.

| | Connector | What Orbit uses it for | Without it | Where the key comes from |
| --- | --- | --- | --- | --- |
| <img src="images/logos/gemini.svg" width="22" alt=""> | **Google Gemini** | All thinking | Orbit cannot run | [Google AI Studio](https://aistudio.google.com/apikey) |
| <img src="images/logos/pinecone.svg" width="20" alt=""> | **Pinecone** | Memory between jobs | Jobs run; nothing is remembered | [Pinecone console](https://app.pinecone.io) |
| <img src="images/logos/deepgram.svg" width="22" alt=""> | **Deepgram** | Hearing and speaking | You type instead | [Deepgram console](https://console.deepgram.com) |
| <img src="images/logos/box.svg" width="22" alt=""> | **Box** | Your files, notes and reports | No file questions | You sign in to Box |
| <img src="images/logos/github.svg" width="22" alt=""> | **GitHub** | Finding skills, opening pull requests | Neither of those | You sign in to GitHub |
| | **Tavily**, as a *Custom API* | Web search | A free search with a lower limit | [Tavily](https://app.tavily.com) |

For Tavily, choose **Custom API**, name it exactly `orbit-tavily`, use the address
`https://api.tavily.com`, and send the key as a `Bearer` header.

**For every connector, set the access policy.** A connector with no policy refuses every Sprite. Use
the name prefix `orbit-`. That admits `orbit-live` and `orbit-dev`. It leaves out the sealed copies,
whose names start with `lab2-`. Do not turn on "allow all Sprites".

For Box, make a folder named `Orbit` and put in it only what Orbit may read.

Using Claude, OpenAI or OpenRouter instead of Gemini is written but
[not tested live](ARCHITECTURE.md#other-ai-companies).

## 4. Make the token for sealed copies

This token can only touch Sprites whose names start with `lab2-orbit-`:

    fly tokens create sprites --org YOUR-ORG --name lab2-orbit --expiry 720h --name-prefix lab2-orbit- --sprite '*=read,create,start,exec,fs,checkpoint,fork,destroy,update'

Save what it prints in a file named `.env` in Orbit's data folder. Make the folder if it is not there.

| System | File |
| --- | --- |
| Windows | `%LOCALAPPDATA%\Orbit\.env` |
| macOS, Linux | `~/.local/share/orbit/.env` |

    SPRITES_TOKEN=paste-it-here

It lasts 30 days (720 hours). The data folder is outside the project, so it cannot be committed by mistake.

## 5. Put it online

    uv run python scripts/deploy.py

The first time, this takes a few minutes. It:

1. makes a Sprite named `orbit-live` and puts the last commit on it;
2. builds the golden Sprite, seals it and saves a checkpoint;
3. gives `orbit-live` permission to fork, run and delete copies of that one, and nothing else;
4. starts Orbit and opens its address to the web.

No key or token is stored on the Sprite. Find the address, then copy your owner key:

    fly sprites url -s orbit-live
    uv run python scripts/deploy.py key      # puts the key on your clipboard

Open the address, press the key button in the panel and paste. The key makes you the owner, so keep
it to yourself. Visitors need no key. They get a few small jobs a day and can never reach your files,
memory, settings or approvals. Change their limits in `orbit.toml`, commit, and deploy again.

To update later: `git pull`, then run the deploy command again.

## 6. Install the Windows app

In the `orbit` folder:

    uv run --managed-python --python 3.12 python -m desktop

Paste your address and your owner key once; Windows keeps both. After that you need no commands:
Orbit starts with Windows, and there is an **Orbit** icon on the desktop and in the Start menu.

| Do this | And Orbit |
| --- | --- |
| Tap **Ctrl + Shift**, then talk | Listens, and sends it when you stop |
| Hold **Ctrl + Shift**, talk and draw round something | Looks only at what is inside the line |
| Click the planet | Opens the panel, to watch the team |
| Press **Esc** | Throws it away, or stops talking |
| Right-click the planet | Minimise, close, or stop starting with Windows |

Any other key pressed with Ctrl + Shift is left alone. If your computer changes keyboard language on
Ctrl + Shift, a tap will do both.

## Run it on your computer only

Connectors answer only from inside a Sprite, so Orbit on your computer goes through a small private one
named `orbit-dev`. Make it once:

    fly sprites create -o YOUR-ORG --skip-console orbit-dev
    fly tokens create sprites --org YOUR-ORG --name orbit-dev --expiry 720h --sprite 'orbit-dev=read,exec,fs,start,services,create,proxy'

Put the token in the same `.env` as `ORBIT_DEV_TOKEN=...`. Then:

    uv run orbit connectors                  # which connectors work
    uv run orbit serve                       # start it; Ctrl+C stops it
    uv run orbit ask "Split a dinner bill."  # in a second terminal

The address is `http://127.0.0.1:8377`, and the owner key is in `.orbit-keys.json` in the data folder.
While it runs, other programs on the same computer can use the local port, and so those connectors.

## If something is wrong

| You see | Do this |
| --- | --- |
| `set SPRITES_TOKEN, or put it in ...` | Do step 4. The message names the file it looked in |
| `commit these first, only committed code is deployed` | Commit your changes, then deploy |
| `there is no Sprite named orbit-dev` | Make it, as [above](#run-it-on-your-computer-only) |
| `orbit-dev has a public address` | Make its address private. Public, anyone could use your connectors |
| A connector is missing from `orbit connectors` | Its access policy does not admit `orbit-` |
| Refusals from Fly after about a month | The token has expired. Make a new one |
| "Memory is off" | Pinecone could not be reached. Jobs still run |
| The AI is busy, or its limit is used up | A free Gemini key has a small daily limit. It resets at midnight Pacific time |
