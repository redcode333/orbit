"""The Sprites API. Only names under one prefix are ever touched, and errors carry no token."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx

from orbit.lab.cloud import DENY_ALL, ExecResult

API = "https://api.sprites.dev"
VERSION = "2026-12-01"
WAITS = (1, 2, 4, 8, 16)
# Refusals that happen before anything is done, so asking again is safe.
TRY_AGAIN = {
    "fork_source_busy",
    "name_being_deleted",
    "rate_limited",
    "sprite_start_failed",
    "storage_busy",
}


class FlyError(Exception):
    def __init__(self, message: str, code: str = "", status: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _events(text: str) -> list[Any]:
    """A reply is one JSON value, or one on each line."""
    try:
        return [json.loads(text)]
    except ValueError:
        found: list[Any] = []
        for line in text.splitlines():
            try:
                found.append(json.loads(line))
            except ValueError:
                continue
        return found


def _problem(response: httpx.Response, events: list[Any]) -> tuple[str, str] | None:
    """The code and message of a failure, which may arrive inside a stream that began well."""
    for event in events:
        if isinstance(event, dict):
            body: dict[str, Any] = event  # pyright: ignore[reportUnknownVariableType]
            error = body.get("error")
            if body.get("type") == "error" or (response.is_error and error):
                if isinstance(error, dict):
                    detail: dict[str, Any] = error  # pyright: ignore[reportUnknownVariableType]
                    return str(detail.get("code", "")), str(detail.get("message", ""))
                return str(body.get("code", "")), str(error)
    if response.is_error:
        return "", response.text[:300]
    return None


class FlyClient:
    def __init__(
        self,
        token: str,
        prefix: str,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.prefix = prefix
        self._token = token
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            base_url=API,
            transport=transport,
            timeout=httpx.Timeout(90, connect=20),
            headers={"Authorization": f"Bearer {token}", "Sprites-Api-Version": VERSION},
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def list_names(self) -> list[str]:
        names: list[str] = []
        params: dict[str, str] = {"prefix": self.prefix}
        while True:
            page = (await self._send("GET", "/v1/sprites", params=params))[0]
            names += [
                sprite["name"]
                for sprite in page["sprites"]
                if sprite["name"].startswith(self.prefix) and sprite.get("status") != "deleting"
            ]
            if not page.get("has_more"):
                return names
            params["continuation_token"] = page["next_continuation_token"]

    async def create(self, name: str) -> None:
        self._ours(name)
        await self._send("POST", "/v1/sprites", json={"name": name}, repeatable=False)

    async def delete(self, name: str) -> None:
        try:
            await self._send("DELETE", self._path(name))
        except FlyError as error:
            if error.status != 404 and error.code != "not_found":
                raise

    async def checkpoints(self, name: str) -> list[str]:
        found = await self._send("GET", self._path(name, "/checkpoints"))
        return [checkpoint["id"] for checkpoint in found[0]]

    async def checkpoint(self, name: str, checkpoint_id: str) -> None:
        path = self._path(name, "/checkpoint")
        await self._send("POST", path, json={"id": checkpoint_id}, repeatable=False, seconds=600)

    async def fork(self, source: str, checkpoint_id: str, name: str) -> None:
        self._ours(name)
        body = {"id": checkpoint_id, "new_sprite_name": name, "ephemeral_disk": True}
        path = self._path(source, "/fork")
        events = await self._send("POST", path, json=body, repeatable=False, seconds=300)
        if not any(event.get("type") == "fork" for event in events):
            raise FlyError(f"Fly did not confirm the fork of {name}")

    async def seal(self, name: str) -> None:
        await self._send("POST", self._path(name, "/policy/network"), json={"rules": DENY_ALL})

    async def policy(self, name: str) -> list[dict[str, str]]:
        found = await self._send("GET", self._path(name, "/policy/network"))
        return found[0].get("rules") or []

    async def run(self, name: str, argv: Sequence[str], seconds: float) -> ExecResult:
        body = {
            "argv": list(argv),
            "stream": False,
            "timeout_ms": min(int(seconds * 1000), 600_000),
            "max_output_bytes": 10_000_000,
        }
        path = self._path(name, "/exec")
        events = await self._send("POST", path, json=body, repeatable=False, seconds=seconds + 30)
        for event in events:
            if event.get("type") == "exec":
                return ExecResult(
                    exit_code=event.get("exit_status", -1),
                    stdout=event.get("stdout", ""),
                    stderr=event.get("stderr", ""),
                )
        raise FlyError(f"Fly gave no result for a command in {name}")

    async def write(self, name: str, path: str, data: bytes) -> None:
        params = {"path": path, "workingDir": "/", "mkdirParents": "true"}
        await self._send("PUT", self._path(name, "/fs/write"), params=params, content=data)

    async def keep_awake(self, name: str, seconds: int) -> None:
        body = {"duration_ms": seconds * 1000}
        await self._send("POST", self._path(name, "/keep-awake"), json=body)

    async def info(self, name: str) -> dict[str, Any]:
        return (await self._send("GET", self._path(name)))[0]

    async def service(self, name: str, service: str, definition: dict[str, Any]) -> None:
        """Define a long-running process, replacing one of the same name."""
        await self._send("PUT", self._path(name, f"/services/{service}"), json=definition)

    def _ours(self, name: str) -> None:
        if not name.startswith(self.prefix) or "/" in name:
            raise FlyError(f"refusing to touch {name!r}: outside the prefix {self.prefix!r}")

    def _path(self, name: str, rest: str = "") -> str:
        self._ours(name)
        return f"/v1/sprites/{name}{rest}"

    async def _send(
        self,
        method: str,
        path: str,
        *,
        repeatable: bool = True,
        seconds: float = 60,
        **request: Any,
    ) -> list[Any]:
        """`repeatable` says it is safe to send again when we cannot tell whether it arrived."""
        for attempt in range(len(WAITS) + 1):
            wait = WAITS[attempt] if attempt < len(WAITS) else None
            try:
                response = await self._http.request(method, path, timeout=seconds, **request)
            except httpx.HTTPError as error:
                if repeatable and wait is not None:
                    await self._sleep(wait)
                    continue
                raise self._error(method, path, type(error).__name__, str(error), 0) from None
            events = _events(response.text) if response.content else []
            problem = _problem(response, events)
            if problem is None:
                return events
            code, message = problem
            status = response.status_code
            busy = status == 429 or code in TRY_AGAIN or (repeatable and status >= 500)
            if busy and wait is not None:
                asked = response.headers.get("Retry-After", "")
                await self._sleep(min(int(asked), 60) if asked.isdigit() else wait)
                continue
            raise self._error(method, path, code, message, status)
        raise AssertionError("unreachable")

    def _error(self, method: str, path: str, code: str, message: str, status: int) -> FlyError:
        text = f"Fly said no to {method} {path}: {status or ''} {code} {message}"
        return FlyError(text.replace(self._token, "<token>")[:600], code, status)
