"""Build a lab on the owner's Fly account from the token in the environment or .env."""

import os
from pathlib import Path

from orbit.config import Limits
from orbit.lab.fly import FlyClient
from orbit.lab.lab import PREFIX, Lab

TOKEN = "SPRITES_TOKEN"


class NoToken(Exception):
    pass


def read_token(env_file: Path) -> str:
    if token := os.environ.get(TOKEN):
        return token
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == TOKEN and value.strip():
                return value.strip().strip("'\"")
    raise NoToken(f"set {TOKEN}, or put it in {env_file}")


def fly_lab(env_file: Path, limits: Limits, owner: str) -> Lab:
    """Everything this owner makes has their id in its name, and nothing else is ever touched."""
    prefix = f"{PREFIX}{owner}-"
    return Lab(FlyClient(read_token(env_file), prefix), limits, prefix)
