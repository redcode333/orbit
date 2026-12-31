"""Sealed copies made from inside a Sprite, with no token stored on it.

Fly service grants let one Sprite fork, run and delete Sprites that carry one label. The calls go
over the Sprite's own socket. Measured there: one call ends after 40 seconds, an argument of more
than about 8,000 characters is refused, and a reply of several hundred KB breaks the socket. So
commands run in the background and are polled, and files move in pieces.

There is no listing, so the copies made here are written down, and only those are ever deleted.
"""

import asyncio
import base64
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from orbit.lab.cloud import ExecResult
from orbit.lab.fly import FlyError
from orbit.lab.golden import CHECKPOINT

SOCKET = "/.sprite/api.sock"
# Characters in one argument, and arguments of data in one call.
PIECE = 6000
PIECES = 6
# Bytes of output read back in one reply.
READ = 150_000
# How long one call may take, leaving room under the bridge's 40 seconds.
CALL_MS = 35_000
WAITS = (1, 2, 4, 8, 16)

log = logging.getLogger("orbit.lab")

# Start the command once, then wait a while for it. Asking again with the same folder only waits.
RUN = r"""
d="$1"; limit="$2"; shift 2
mkdir -p "$d"
if mkdir "$d/started" 2>/dev/null; then
  nohup sh -c 'd="$1"; t="$2"; shift 2
    timeout -k 5 "$t" "$@" >"$d/out" 2>"$d/err"; echo $? >"$d/new"; mv "$d/new" "$d/code"' \
    run "$d" "$limit" "$@" </dev/null >/dev/null 2>&1 &
fi
i=0
while [ ! -e "$d/code" ] && [ $i -lt 250 ]; do sleep 0.1; i=$((i+1)); done
[ -e "$d/code" ] || exit 0
cat "$d/code"
wc -c <"$d/out"
tail -c 2000 "$d/err" | base64 -w0; echo
head -c READ "$d/out" | base64 -w0; echo
""".replace("READ", str(READ))
REST = 'tail -c +"$2" "$1/out" | head -c READ | base64 -w0'.replace("READ", str(READ))
PUT = 'd="$1"; n="$2"; shift 2; mkdir -p "$d"; for p; do printf %s "$p" >"$d/$n"; n=$((n+1)); done'
JOIN = (
    '[ -d "$1" ] || exit 0; mkdir -p "$(dirname "$2")"; '
    '(cd "$1" && ls | sort -n | xargs cat) | base64 -d >"$2" && rm -rf "$1"'
)
LOAD = "import json,os,sys;a=json.load(open(sys.argv[1]));os.execvp(a[0],a)"


class GrantCloud:
    """The `Cloud` the lab needs. It cannot create a Sprite, seal one or list any."""

    def __init__(
        self,
        prefix: str,
        golden: str,
        registry: Path,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.prefix = prefix
        self.golden = golden
        self.registry = registry
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            base_url="http://sprite-env",
            transport=transport or httpx.AsyncHTTPTransport(uds=SOCKET),
            timeout=httpx.Timeout(45),
        )

    async def close(self) -> None:
        await self._http.aclose()

    # What was made here

    def _made(self) -> list[str]:
        if not self.registry.is_file():
            return []
        return list(json.loads(self.registry.read_text(encoding="utf-8")))

    def _record(self, names: list[str]) -> None:
        part = self.registry.with_suffix(".part")
        part.write_text(json.dumps(names), encoding="utf-8")
        part.replace(self.registry)

    async def list_names(self) -> list[str]:
        return [self.golden, *self._made()]

    async def checkpoints(self, name: str) -> list[str]:
        return [CHECKPOINT] if name == self.golden else []

    # Not allowed from here: the golden Sprite is built and sealed at deploy time.

    async def create(self, name: str) -> None:
        raise FlyError("the golden Sprite is missing: deploy again to build it")

    async def checkpoint(self, name: str, checkpoint_id: str) -> None:
        raise FlyError("a checkpoint cannot be made from here")

    async def seal(self, name: str) -> None:
        raise FlyError("a network policy cannot be set from here")

    # Copies

    async def fork(self, source: str, checkpoint_id: str, name: str) -> None:
        self._ours(name)
        # Written down first, so that a copy half made is still deleted later.
        self._record([*self._made(), name])
        body = {"id": checkpoint_id, "new_sprite_name": name, "ephemeral_disk": True}
        await self._control(source, "fork", body, repeatable=False)

    async def delete(self, name: str) -> None:
        self._ours(name)
        if name == self.golden:
            raise FlyError("refusing to delete the golden Sprite")
        try:
            await self._control(name, "destroy", None)
        except FlyError as error:
            if error.status != 404 and error.code != "sprite_deleted":
                raise
        self._record([made for made in self._made() if made != name])

    async def policy(self, name: str) -> list[dict[str, str]]:
        """Asked of the copy itself, which can read its own policy but not change it."""
        found = await self._exec(name, ["sprite-env", "policy", "network", "get"])
        try:
            return json.loads(found.stdout).get("rules") or []
        except (ValueError, AttributeError):
            raise FlyError(f"{name} did not say what its network policy is") from None

    async def run(self, name: str, argv: Sequence[str], seconds: float) -> ExecResult:
        folder = f"/tmp/orbit-run-{secrets.token_hex(12)}"
        command = list(argv)
        if any(len(argument) > PIECE for argument in command):
            await self.write(name, f"{folder}.argv", json.dumps(command).encode())
            command = ["python3", "-I", "-c", LOAD, f"{folder}.argv"]
        limit = str(int(seconds) + 1)
        ends = time.monotonic() + seconds + 30
        while True:
            answer = await self._exec(name, ["sh", "-c", RUN, "orbit", folder, limit, *command])
            lines = answer.stdout.split("\n")
            if len(lines) >= 4:
                break
            if answer.exit_code or time.monotonic() > ends:
                raise FlyError(f"no result from a command in {name}: {answer.stderr[-300:]}")
        code, size, err, out = lines[:4]
        output = base64.b64decode(out)
        while len(output) < int(size):
            rest = ["sh", "-c", REST, "orbit", folder, str(len(output) + 1)]
            piece = base64.b64decode((await self._exec(name, rest)).stdout.strip())
            if not piece:
                break
            output += piece
        return ExecResult(
            exit_code=int(code),
            stdout=output.decode("utf-8", "replace"),
            stderr=base64.b64decode(err).decode("utf-8", "replace"),
        )

    async def write(self, name: str, path: str, data: bytes) -> None:
        folder = f"/tmp/orbit-write-{secrets.token_hex(12)}"
        text = base64.b64encode(data).decode()
        pieces = [text[i : i + PIECE] for i in range(0, len(text), PIECE)] or [""]
        for first in range(0, len(pieces), PIECES):
            group = pieces[first : first + PIECES]
            await self._must(name, ["sh", "-c", PUT, "orbit", folder, str(first), *group])
        await self._must(name, ["sh", "-c", JOIN, "orbit", folder, path])

    async def keep_awake(self, name: str, seconds: int) -> None:
        """Only a hint: a copy that sleeps wakes on its next command."""
        try:
            await self._must(name, ["sprite-env", "keep-awake", "--for", f"{seconds}s"])
        except FlyError as error:
            log.info("%s was not kept awake: %s", name, error)

    # Calls

    def _ours(self, name: str) -> None:
        if not name.startswith(self.prefix) or "/" in name:
            raise FlyError(f"refusing to touch {name!r}: outside the prefix {self.prefix!r}")

    async def _must(self, name: str, argv: list[str]) -> None:
        answer = await self._exec(name, argv)
        if answer.exit_code:
            raise FlyError(f"a command in {name} failed: {answer.stderr[-300:]}")

    async def _exec(self, name: str, argv: list[str]) -> ExecResult:
        """One short command. Every one given here may safely be run twice."""
        body = {"argv": argv, "timeout_ms": CALL_MS, "max_output_bytes": 2 * READ}
        found = await self._control(name, "exec", body)
        return ExecResult(
            exit_code=int(found.get("exit_status", -1)),
            stdout=found.get("stdout", ""),
            stderr=found.get("stderr", ""),
        )

    async def _control(
        self, name: str, what: str, body: dict[str, Any] | None, *, repeatable: bool = True
    ) -> dict[str, Any]:
        """`repeatable` says it is safe to send again when we cannot tell whether it arrived."""
        path = f"/v1/sprites/{quote(name, safe='')}/control/{what}"
        for wait in (*WAITS, None):
            try:
                response = await self._http.post(path, json=body)
            except httpx.ConnectError as error:
                # Nothing was sent. The socket goes away for a while now and then.
                if wait is None:
                    raise FlyError(f"could not reach Fly: {type(error).__name__}") from None
                await self._sleep(wait)
                continue
            except httpx.HTTPError as error:
                if repeatable and wait is not None:
                    await self._sleep(wait)
                    continue
                raise FlyError(f"could not reach Fly: {type(error).__name__}") from None
            try:
                found: dict[str, Any] = response.json()
            except ValueError:
                found = {}
            if response.is_success:
                return found
            said = found.get("error")
            code = str(said.get("code", "")) if isinstance(said, dict) else str(said or "")  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            status = response.status_code
            busy = status == 429 or (repeatable and status >= 500)
            if busy and wait is not None:
                await self._sleep(wait)
                continue
            raise FlyError(f"Fly said no to {what} on {name}: {status} {code}"[:300], code, status)
        raise AssertionError("unreachable")
