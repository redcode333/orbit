"""The golden Sprite: built online from the recipe, sealed, checkpointed, then only forked."""

import hashlib
from pathlib import Path

from orbit.lab.cloud import DENY_ALL, Cloud

HERE = Path(__file__).parent
CHECKPOINT = "sealed"
BUILD_FOLDER = "/tmp/orbit-golden"
BUILD_SECONDS = 590


class BuildFailed(Exception):
    pass


def sources() -> dict[str, bytes]:
    """Everything that goes into the golden Sprite, with Linux line endings."""
    files = [HERE / "recipe.sh", *sorted((HERE / "guest").glob("*.py"))]
    return {file.name: file.read_bytes().replace(b"\r\n", b"\n") for file in files}


def golden_name(prefix: str) -> str:
    digest = hashlib.sha256()
    for name, data in sources().items():
        digest.update(f"{name}\0{len(data)}\0".encode() + data)
    return f"{prefix}golden-{digest.hexdigest()[:10]}"


async def ensure_golden(cloud: Cloud, prefix: str) -> str:
    """Return the golden Sprite's name, building it if this recipe has none yet."""
    name = golden_name(prefix)
    if name in await cloud.list_names():
        if CHECKPOINT in await cloud.checkpoints(name):
            return name
        await cloud.delete(name)  # a build that did not finish
    await cloud.create(name)
    for file, data in sources().items():
        await cloud.write(name, f"{BUILD_FOLDER}/{file}", data)
    command = ["sudo", "-n", "bash", f"{BUILD_FOLDER}/recipe.sh"]
    built = await cloud.run(name, command, BUILD_SECONDS)
    if built.exit_code:
        raise BuildFailed(f"the recipe failed: {built.stderr[-800:]}")
    await cloud.seal(name)
    if await cloud.policy(name) != DENY_ALL:
        raise BuildFailed("the golden Sprite's network policy did not stick")
    await cloud.checkpoint(name, CHECKPOINT)
    if CHECKPOINT not in await cloud.checkpoints(name):
        raise BuildFailed("the checkpoint was not saved")
    return name
