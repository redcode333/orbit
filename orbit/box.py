"""Box, through the connector that holds the sign-in. No key or token is ever held here.

Orbit works inside one folder, "Orbit". This can list it, download from it, make its own
subfolders and upload a new file. It has no way to delete, share or change anything.

The sign-in behind the connector can do more than this, so the limit is this code's.
"""

import asyncio
import json
from collections.abc import Sequence
from typing import Any, cast
from urllib.parse import urlsplit

import httpx

from orbit.models import Frozen

ROOT = "Orbit"
NOTES = "Notes"
REPORTS = "Reports"
# What Orbit itself writes is not read back as the owner's data.
OURS = (NOTES, REPORTS)
PAGE = 1000
MOST_FILES = 5000
AT_ONCE = 8
# Where Box may send a download on to.
DOWNLOADS = (".boxcloud.com", ".box.com")


class BoxError(Exception):
    pass


class BoxFile(Frozen):
    id: str
    name: str
    size: int


def _conflict(found: dict[str, Any]) -> str:
    """The id of what already has that name."""
    conflicts: Any = found["context_info"]["conflicts"]
    first: Any = cast("list[Any]", conflicts)[0] if isinstance(conflicts, list) else conflicts
    return str(first["id"])


class Box:
    def __init__(self, address: str, http: httpx.AsyncClient) -> None:
        self._address = address
        self._http = http
        self._root = ""

    async def files(self) -> list[BoxFile]:
        """Every file in Orbit and in the owner's folders directly under it."""
        found: list[BoxFile] = []
        folders: list[str] = []
        for entry in await self._items(await self._orbit()):
            if entry["type"] == "file":
                found.append(self._file(entry))
            elif entry["type"] == "folder" and entry["name"] not in OURS:
                folders.append(str(entry["id"]))
        for folder in folders:
            inside = await self._items(folder)
            found += [self._file(e) for e in inside if e["type"] == "file"]
        if len(found) > MOST_FILES:
            raise BoxError(f"there are more than {MOST_FILES} files in {ROOT}")
        # Of two that are the same, the one with the shorter name is taken as the original.
        return sorted(found, key=lambda f: (len(f.name), f.name, f.id))

    async def saved(self) -> list[tuple[str, BoxFile]]:
        """What Orbit itself wrote: its notes and reports, each with the folder it is in."""
        found: list[tuple[str, BoxFile]] = []
        for folder in OURS:
            inside = await self._items(await self._folder(folder, await self._orbit()))
            found += [(folder, self._file(e)) for e in inside if e["type"] == "file"]
        return found

    async def download(self, files: Sequence[BoxFile]) -> list[bytes]:
        """Only ever given what `files` listed, so nothing outside Orbit is asked for."""
        turns = asyncio.Semaphore(AT_ONCE)

        async def one(file: BoxFile) -> bytes:
            async with turns:
                return await self._content(file.id)

        return list(await asyncio.gather(*map(one, files)))

    async def upload(self, folder: str, name: str, content: bytes) -> str:
        """A new file in Orbit/Notes or Orbit/Reports. Returns the name it was saved under."""
        if folder not in OURS:
            raise BoxError("Orbit only writes into its Notes and Reports folders")
        parent = await self._folder(folder, await self._orbit())
        stem, dot, end = name.rpartition(".")
        for number in range(1, 20):
            called = name if number == 1 else f"{stem} ({number}){dot}{end}"
            attributes = json.dumps({"name": called, "parent": {"id": parent}})
            response = await self._send(
                "POST",
                "/upload/files/content",
                data={"attributes": attributes},
                files={"file": (called, content, "application/octet-stream")},
            )
            if response.status_code == 201:
                return called
            if response.status_code != 409:
                raise BoxError(f"Box said {response.status_code} to the upload")
        raise BoxError("too many files already have that name")

    async def _orbit(self) -> str:
        if not self._root:
            self._root = await self._folder(ROOT, "0")
        return self._root

    async def _folder(self, name: str, parent: str) -> str:
        """Make it, or learn from the refusal which one already has the name.

        This never lists the folder above, so nothing outside Orbit is read.
        """
        body = {"name": name, "parent": {"id": parent}}
        response = await self._send("POST", "/2.0/folders", json=body)
        try:
            if response.status_code == 201:
                return str(response.json()["id"])
            if response.status_code == 409:
                return _conflict(response.json())
        except (ValueError, KeyError, IndexError):
            raise BoxError("Box did not say which folder is Orbit's") from None
        raise BoxError(f"Box said {response.status_code} when asked for the folder {name}")

    def _file(self, entry: dict[str, Any]) -> BoxFile:
        return BoxFile(id=str(entry["id"]), name=str(entry["name"]), size=int(entry["size"]))

    async def _items(self, folder: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        while True:
            path = f"/2.0/folders/{folder}/items"
            params = {"fields": "name,size", "limit": PAGE, "offset": len(found)}
            response = await self._send("GET", path, params=params)
            if response.status_code != 200:
                raise BoxError(f"Box said {response.status_code} when listing")
            body = response.json()
            found += body["entries"]
            if not body["entries"] or len(found) >= min(body["total_count"], MOST_FILES + 1):
                return found

    async def _content(self, file_id: str) -> bytes:
        response = await self._send("GET", f"/2.0/files/{file_id}/content")
        if response.status_code in (301, 302, 303, 307):
            response = await self._follow(response.headers.get("Location", ""))
        if response.status_code != 200:
            raise BoxError(f"Box said {response.status_code} to a download")
        return response.content

    async def _follow(self, where: str) -> httpx.Response:
        """A download host of Box's own, over https, with nothing of ours sent to it."""
        address = urlsplit(where)
        host = address.hostname or ""
        if address.scheme != "https" or not host.endswith(DOWNLOADS):
            raise BoxError("Box sent a download somewhere unexpected")
        try:
            return await self._http.get(where, timeout=60, follow_redirects=False)
        except httpx.HTTPError as error:
            raise BoxError(f"could not download: {type(error).__name__}") from None

    async def _send(self, method: str, path: str, **more: Any) -> httpx.Response:
        for wait in (1, 3, None):
            try:
                response = await self._http.request(
                    method, self._address + path, timeout=60, follow_redirects=False, **more
                )
            except httpx.HTTPError as error:
                raise BoxError(f"could not reach Box: {type(error).__name__}") from None
            if response.status_code != 429 or wait is None:
                return response
            await asyncio.sleep(wait)
        raise AssertionError("unreachable")
