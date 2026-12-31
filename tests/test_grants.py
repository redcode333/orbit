"""The in-Sprite copies, against a stand-in for the bridge that keeps to its limits.

The stand-in runs the commands for real in a local shell, so the scripts themselves are tested.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from orbit.lab.fly import FlyError
from orbit.lab.grants import PIECE, GrantCloud

from .fake_cloud import FakeCloud

PREFIX = "lab2-orbit-live-ab12-"
GOLDEN = f"{PREFIX}golden-1"
SHELL = shutil.which("sh")
needs_linux = pytest.mark.skipif(os.name == "nt", reason="needs a Linux shell")


class Bridge:
    def __init__(self) -> None:
        self.sprites: set[str] = {GOLDEN, "orbit", f"lab2-orbit-{'f' * 8}-copy-1"}
        self.calls: list[tuple[str, str]] = []
        self.broken = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        _, _, _, name, _, what = request.url.path.split("/")
        self.calls.append((what, name))
        if self.broken:
            self.broken -= 1
            raise httpx.ConnectError("no socket")
        body: dict[str, Any] = json.loads(request.content or "null") or {}
        if name not in self.sprites:
            return httpx.Response(404, json={"error": {"code": "not_found"}})
        if what == "fork":
            self.sprites.add(body["new_sprite_name"])
            return httpx.Response(200, json={})
        if what == "destroy":
            self.sprites.discard(name)
            return httpx.Response(200, json={})
        argv: list[str] = body["argv"]
        if any(len(a) > 8000 for a in argv):
            return httpx.Response(400, json={"error": {"code": "invalid_argv"}})
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
        if len(done.stdout) > 300_000:
            return httpx.Response(502, json={"error": "bridge_error"})
        out = {"exit_status": done.returncode, "stdout": done.stdout, "stderr": done.stderr}
        return httpx.Response(200, json=out)


async def _no_wait(seconds: float) -> None:
    pass


def cloud(tmp_path: Path, bridge: Bridge) -> GrantCloud:
    registry = tmp_path / "copies.json"
    return GrantCloud(PREFIX, GOLDEN, registry, httpx.MockTransport(bridge), _no_wait)


async def test_only_copies_made_here_are_listed_and_deleted(tmp_path: Path) -> None:
    bridge = Bridge()
    sprites = cloud(tmp_path, bridge)
    assert await sprites.list_names() == [GOLDEN]
    await sprites.fork(GOLDEN, "sealed", f"{PREFIX}copy-1")
    # A second run of the same program sees what the first made.
    again = cloud(tmp_path, bridge)
    assert await again.list_names() == [GOLDEN, f"{PREFIX}copy-1"]
    await again.delete(f"{PREFIX}copy-1")
    await again.delete(f"{PREFIX}copy-never")
    assert await again.list_names() == [GOLDEN]
    for name in ("orbit", f"lab2-orbit-{'f' * 8}-copy-1", GOLDEN):
        with pytest.raises(FlyError):
            await again.delete(name)
        assert name in bridge.sprites


async def test_a_socket_that_is_gone_for_a_moment_is_waited_for(tmp_path: Path) -> None:
    bridge = Bridge()
    bridge.broken = 2
    await cloud(tmp_path, bridge).fork(GOLDEN, "sealed", f"{PREFIX}copy-1")
    assert f"{PREFIX}copy-1" in bridge.sprites


async def test_the_golden_sprite_cannot_be_made_or_sealed_from_here(tmp_path: Path) -> None:
    sprites = cloud(tmp_path, Bridge())
    for call in (sprites.create(GOLDEN), sprites.seal(GOLDEN)):
        with pytest.raises(FlyError):
            await call
    assert await sprites.checkpoints(GOLDEN) == ["sealed"]


@needs_linux
async def test_long_output_long_arguments_and_big_files(tmp_path: Path) -> None:
    sprites = cloud(tmp_path, Bridge())
    name = f"{PREFIX}copy-1"
    await sprites.fork(GOLDEN, "sealed", name)
    long = "x" * (PIECE * 3)
    echoed = await sprites.run(name, ["sh", "-c", 'printf %s "$1"; echo no >&2', "a", long], 10)
    assert (echoed.exit_code, echoed.stdout, echoed.stderr) == (0, long, "no\n")
    big = await sprites.run(name, ["sh", "-c", "head -c 500000 /dev/zero | tr '\\0' z"], 10)
    assert big.stdout == "z" * 500_000
    data = os.urandom(200_000)
    await sprites.write(name, str(tmp_path / "deep" / "file"), data)
    assert (tmp_path / "deep" / "file").read_bytes() == data
    slow = await sprites.run(name, ["sh", "-c", "sleep 30; echo late"], 1)
    assert slow.exit_code == 124


async def test_live_and_laptop_names_can_never_overlap() -> None:
    from orbit.app import live_prefix
    from orbit.config import Limits
    from orbit.lab.lab import PREFIX as LAB
    from orbit.lab.lab import Lab

    live, laptop = live_prefix("0a1b2c3d"), f"{LAB}0a1b2c3d-"
    assert not live.startswith(laptop) and not laptop.startswith(live)
    shared = FakeCloud()
    one, two = (
        Lab(shared, Limits(spare_copies=2), laptop),
        Lab(shared, Limits(spare_copies=2), live),
    )
    await one.start()
    await two.start()
    async with one.copy("j", "x") as mine, two.copy("j", "x") as theirs:
        await two.tidy()
        await one.tidy()
        assert {mine.name, theirs.name} <= set(shared.forks)
    await one.close()
    assert [n for n in shared.sprites if n.startswith(live)]
    await two.close()
