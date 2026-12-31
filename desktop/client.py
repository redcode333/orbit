"""Talking to the Orbit site with the owner's key. The key goes in headers and bodies, never in
an address, and is kept in Windows Credential Manager."""

import base64
import re
from urllib.parse import urlsplit

import httpx
import keyring

ADDRESS = "https://orbit-live-caes3.sprites.app"
SERVICE = "Orbit"
NAME = "owner key"
PAGE = {"X-Orbit": "1"}
# A name with a dot in it, or a number address: each part of a name is at most 63 long.
HOST = re.compile(r"(?i)([a-z0-9-]{1,63}\.)+[a-z0-9-]{1,63}")
NOT_AN_ADDRESS = (
    f"That is not Orbit's address. It is {ADDRESS} and your key goes in the second box."
)


class Refused(Exception):
    """Something to show the owner, in plain words."""


class Unreachable(Refused):
    """Nothing wrong with the key: there is no answer yet."""


def safe(address: str) -> str:
    """The key is only ever sent over HTTPS, or to this computer."""
    address = address.strip().rstrip("/")
    try:
        parts = urlsplit(address)
        _ = parts.port  # raises if it is not a number
    except ValueError:
        raise Refused(NOT_AN_ADDRESS) from None
    local = parts.hostname in ("127.0.0.1", "localhost")
    # Anything else, a pasted key included, is refused before it is looked up anywhere.
    named = local or HOST.fullmatch(parts.hostname or "")
    if not named or parts.scheme not in ("https", "http") or parts.path or parts.query:
        raise Refused(NOT_AN_ADDRESS)
    if parts.scheme == "http" and not local:
        raise Refused("The address has to start with https://")
    return address


def saved_key() -> str:
    return keyring.get_password(SERVICE, NAME) or ""


def save_key(key: str) -> None:
    keyring.set_password(SERVICE, NAME, key)


def saved_address() -> str:
    """Your Orbit's address, once you have signed in to it."""
    return keyring.get_password(SERVICE, "address") or ""


def save_address(address: str) -> None:
    keyring.set_password(SERVICE, "address", address)


class Client:
    def __init__(self, address: str, key: str) -> None:
        self.address = safe(address)
        self._key = key

    def sign_in(self) -> dict[str, str]:
        """The panel's cookie, so that the key itself is never put into the page."""
        response = self._post("/api/login", {"key": self._key}, 30)
        if response.status_code != 200:
            raise Refused("That key was not accepted.")
        return dict(response.cookies)

    def look(self, picture: bytes | None, words: str) -> tuple[str, str]:
        """What was said, with anything circled. The answer, and the job it started if any."""
        sent = base64.b64encode(picture).decode() if picture else ""
        response = self._post("/api/look", {"picture": sent, "question": words}, 180)
        try:
            found = response.json()
            if response.status_code == 200:
                return str(found["answer"]), str(found["job"])
            raise Refused(str(found["detail"]))
        except (ValueError, KeyError, TypeError):
            raise Refused("Something went wrong. Try again.") from None

    def _post(self, path: str, body: dict[str, str], seconds: float) -> httpx.Response:
        headers = PAGE | {"Authorization": f"Bearer {self._key}"}
        try:
            return httpx.post(self.address + path, json=body, headers=headers, timeout=seconds)
        except httpx.HTTPError:
            raise Unreachable("I cannot reach Orbit. Check the internet connection.") from None
