"""A Box that lives in memory and answers as the real one did when tried."""

import json
import re
from dataclasses import dataclass, field

import httpx

from orbit.box import Box


@dataclass
class Entry:
    name: str
    parent: str
    data: bytes | None = None


@dataclass
class FakeBox:
    entries: dict[str, Entry] = field(default_factory=dict[str, Entry])
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def add(self, name: str, parent: str = "0", data: bytes | None = None) -> str:
        made = str(100 + len(self.entries))
        self.entries[made] = Entry(name, parent, data)
        return made

    def under(self, name: str, parent: str) -> str | None:
        return next(
            (k for k, e in self.entries.items() if (e.name, e.parent) == (name, parent)), None
        )

    def folder(self, *names: str) -> str:
        at = "0"
        for name in names:
            at = self.under(name, at) or self.add(name, at)
        return at

    def client(self) -> Box:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self._answer))
        return Box("http://gateway/box/one", http)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/box/one")
        self.calls.append((request.method, path))
        assert "authorization" not in request.headers
        if path == "/2.0/folders":
            body = json.loads(request.content)
            name, parent = body["name"], body["parent"]["id"]
            if found := self.under(name, parent):
                return httpx.Response(409, json={"context_info": {"conflicts": [{"id": found}]}})
            return httpx.Response(201, json={"id": self.add(name, parent)})
        if listed := re.fullmatch(r"/2\.0/folders/(\d+)/items", path):
            inside = [
                {
                    "id": key,
                    "name": e.name,
                    "type": "folder" if e.data is None else "file",
                    "size": len(e.data or b""),
                }
                for key, e in self.entries.items()
                if e.parent == listed[1]
            ]
            start = int(request.url.params["offset"])
            page = inside[start : start + int(request.url.params["limit"])]
            return httpx.Response(200, json={"entries": page, "total_count": len(inside)})
        if found_file := re.fullmatch(r"/2\.0/files/(\d+)/content", path):
            return httpx.Response(200, content=self.entries[found_file[1]].data or b"")
        if path == "/upload/files/content":
            text = request.content.decode("utf-8", "replace")
            attributes = json.loads(re.search(r"\{\"name\".*?\}\}", text)[0])  # pyright: ignore
            name, parent = attributes["name"], attributes["parent"]["id"]
            if self.under(name, parent):
                return httpx.Response(409, json={})
            content = text.split("Content-Type: text/markdown\r\n\r\n")[1].split("\r\n--")[0]
            self.add(name, parent, content.encode())
            return httpx.Response(201, json={})
        return httpx.Response(403, json={"error": "not supported"})
