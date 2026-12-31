"""Put the committed code on the Sprite `orbit-live`, or copy its owner key.

    uv run python scripts/deploy.py        # deploy the last commit
    uv run python scripts/deploy.py key    # copy the owner key to the clipboard
    uv run python scripts/deploy.py replay JOB_ID    # keep a live job as the replay

Needs `fly` signed in, and the SPRITES_TOKEN that running Orbit here already uses. Nothing secret
goes to the Sprite and nothing secret is printed.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from orbit.app import live_prefix
from orbit.lab.connect import read_token
from orbit.lab.fly import FlyClient
from orbit.lab.golden import ensure_golden
from orbit.paths import data_dir
from orbit.site import REPLAY

NAME = "orbit-live"
# The golden Sprite and every copy of it carry this, and the grants reach nothing without it.
COPY_LABEL = "orbit-live-copy"
ALLOWED = ("exec", "destroy", "fork")
SHIPPED = ("orbit", "orbit.toml", "pyproject.toml", "uv.lock", "design/orbit-demo.html")
ROOT = Path(__file__).resolve().parent.parent
HOME = "/home/sprite/orbit"
APP = f"{HOME}/app"
DATA = f"{HOME}/data"
START = f"cd {APP} && ORBIT_HOME={DATA} exec {APP}/.venv/bin/orbit serve --hosted"


def fly() -> str:
    found = shutil.which("fly") or str(Path.home() / ".fly" / "bin" / "fly.exe")
    if not Path(found).is_file():
        raise SystemExit("install flyctl and run `fly auth login` first")
    return found


def run(*args: str, data: bytes | None = None, check: bool = True) -> str:
    environment = {**os.environ, "FLY_NO_PROMPT": "1"}
    done = subprocess.run(
        [fly(), "sprites", *args], input=data, capture_output=True, env=environment, check=False
    )
    said = done.stdout.decode("utf-8", "replace")
    if check and done.returncode:
        wrong = done.stderr.decode("utf-8", "replace")
        raise SystemExit(f"fly sprites {args[0]} failed:\n{said[-800:]}{wrong[-800:]}")
    return said


def on_sprite(script: str, data: bytes | None = None, check: bool = True) -> str:
    stdin = ("--stdin",) if data is not None else ()
    return run("exec", "-s", NAME, *stdin, "--", "bash", "-lc", script, data=data, check=check)


def prepare() -> None:
    if NAME not in run("list").split():
        print(f"creating {NAME}")
        run("create", NAME, "--skip-console")
    run("labels", "add", NAME, NAME)
    there = run("grants", "list")
    for what in ALLOWED:
        grant = f"{NAME}-{what}"
        if grant not in there:
            print(f"creating the grant {grant}")
            run(
                "grants",
                "create",
                grant,
                "--service",
                f"sprite.{what}",
                "--source-label",
                NAME,
                "--target-label",
                COPY_LABEL,
                "--description",
                f"Orbit live: {what} its own sealed copies only",
            )


def upload() -> None:
    changed = subprocess.run(
        ["git", "status", "--porcelain", "--", *SHIPPED],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    if changed:
        raise SystemExit(f"commit these first, only committed code is deployed:\n{changed}")
    packed = subprocess.run(
        ["git", "archive", "--format=tar", "HEAD", *SHIPPED, "README.md"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    print("uploading the code")
    on_sprite(f"mkdir -p {APP} {DATA} && rm -rf {APP}/orbit && tar x -C {APP}", data=packed)
    print("installing")
    on_sprite(f"cd {APP} && uv sync --no-dev --frozen")


def owner_on_sprite() -> str:
    code = (
        "from orbit.identity import owner_id; from orbit.paths import data_dir; "
        "print(owner_id(data_dir() / 'orbit.db'))"
    )
    said = on_sprite(f'cd {APP} && ORBIT_HOME={DATA} .venv/bin/python -c "{code}"')
    return said.split()[-1]


async def build_golden(prefix: str) -> str:
    """Built from here, because the Sprite may not create or seal Sprites."""
    cloud = FlyClient(read_token(data_dir() / ".env"), prefix)
    try:
        name = await ensure_golden(cloud, prefix)
        for old in await cloud.list_names():
            if old.startswith(f"{prefix}golden-") and old != name:
                await cloud.delete(old)
        return name
    finally:
        await cloud.close()


def start() -> None:
    for old in ("http", "orbit"):
        on_sprite(f"sprite-env services delete {old}", check=False)
    on_sprite(
        "sprite-env services create orbit --restart always --http-port 8080 "
        f"-- /bin/bash -lc '{START}'"
    )
    run("config", "update", "-s", NAME, "--url-auth", "public")


def copy_key() -> None:
    said = on_sprite(f"cat {DATA}/.orbit-keys.json")
    key = json.loads(said[said.index("{") :])["owner"]
    command = "clip" if os.name == "nt" else "pbcopy"
    subprocess.run([command], input=key.encode(), check=True)
    print("The owner key is on your clipboard. Paste it into the panel's sign-in box.")


def record(job_id: str) -> None:
    """Write one finished job's events to the replay file, exactly as the database holds them."""
    if not job_id.isalnum():
        raise SystemExit("that is not a job id")
    code = f"""
import json, sys
from orbit.db import Database
from orbit.paths import data_dir
from orbit.store import Store
events = Store(Database(data_dir() / "orbit.db")).job_events("{job_id}")
done = [e for e in events if e.kind == "job_state" and e.data.get("state") == "done"]
if not done:
    sys.exit("that job did not finish")
made = [e.model_dump(mode="json") for e in events]
print(json.dumps({{"recorded": made[0]["time"], "events": made}}))
"""
    said = on_sprite(f"cd {APP} && ORBIT_HOME={DATA} .venv/bin/python -", data=code.encode())
    found = json.loads(said[said.index("{") :])
    REPLAY.write_bytes((json.dumps(found, indent=1) + "\n").encode())
    print(f"kept {len(found['events'])} events in {REPLAY.name}. Commit it and deploy.")


def main() -> None:
    if sys.argv[1:] == ["key"]:
        copy_key()
        return
    if len(sys.argv) == 3 and sys.argv[1] == "replay":
        record(sys.argv[2])
        return
    prepare()
    on_sprite("sprite-env services stop orbit", check=False)
    upload()
    print("checking the golden Sprite (building it takes a few minutes the first time)")
    golden = asyncio.run(build_golden(live_prefix(owner_on_sprite())))
    run("labels", "add", COPY_LABEL, golden)
    print("starting")
    start()
    print(on_sprite("sleep 20; sprite-env services logs orbit --lines 30", check=False))


if __name__ == "__main__":
    main()
