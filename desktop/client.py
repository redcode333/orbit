"""Talking to the Orbit site with the owner's key. The key goes in headers and bodies, never in
an address, and is kept in Windows Credential Manager."""

import base64
from urllib.parse import urlsplit

import httpx
import keyring

ADDRESS = "https://orbit-live-caes3.sprites.app"
SERVICE = "Orbit"
NAME = "owner key"
PAGE = {"X-Orbit": "1"}


class Refused(Exception):
    """Something to show the owner, in plain words."""


def safe(address: str) -> str:
    """The key is only ever sent over HTTPS, or to this computer."""
    address = address.strip().rstrip("/")
    parts = urlsplit(address)
    local = parts.hostname in ("127.0.0.1", "localhost")
    if not parts.hostname or parts.scheme not in ("https", "http"):
        raise Refused("That is not a web address.")
    if parts.scheme == "http" and not local:
        raise Refused("The address has to start with https://")
    return address


def saved_key() -> str:
    return keyring.get_password(SERVICE, NAME) or ""


def save_key(key: str) -> None:
    keyring.set_password(SERVICE, NAME, key)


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

    def look(self, picture: bytes, question: str) -> str:
        body = {"picture": base64.b64encode(picture).decode(), "question": question}
        response = self._post("/api/look", body, 180)
        try:
            found = response.json()
            if response.status_code == 200:
                return str(found["answer"])
            raise Refused(str(found["detail"]))
        except (ValueError, KeyError, TypeError):
            raise Refused("Something went wrong. Try again.") from None

    def _post(self, path: str, body: dict[str, str], seconds: float) -> httpx.Response:
        headers = PAGE | {"Authorization": f"Bearer {self._key}"}
        try:
            return httpx.post(self.address + path, json=body, headers=headers, timeout=seconds)
        except httpx.HTTPError:
            raise Refused("I cannot reach Orbit. Check the internet connection.") from None
