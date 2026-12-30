"""Build a lab on the owner's Fly account from the token in the environment or a .env file."""

import os
from pathlib import Path

from orbit.config import Limits
from orbit.lab.fly import FlyClient
from orbit.lab.lab import PREFIX, Lab

TOKEN = "SPRITES_TOKEN"


class NoToken(Exception):
    pass


def read_setting(env_file: Path, wanted: str) -> str:
    """From the environment, or failing that from the .env file."""
    if value := os.environ.get(wanted):
        return value
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == wanted and value.strip():
                return value.strip().strip("'\"")
    raise NoToken(f"set {wanted}, or put it in {env_file}")


def read_token(env_file: Path) -> str:
    return read_setting(env_file, TOKEN)


def fly_lab(env_file: Path, limits: Limits, owner: str) -> Lab:
    """Everything this owner makes has their id in its name, and nothing else is ever touched."""
    prefix = f"{PREFIX}{owner}-"
    return Lab(FlyClient(read_token(env_file), prefix), limits, prefix)
