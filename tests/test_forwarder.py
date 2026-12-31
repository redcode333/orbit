import asyncio
import json
import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import httpx
import pytest

from orbit.bridge.connect import listed
from orbit.bridge.forwarder import serve

LIST = {
    "connections": [
        {"provider": "gemini", "id": "g1"},
        {"provider": "pinecone", "id": "p1"},
        {"provider": "box", "id": "b1"},
        {
            "provider": "custom_api",
            "id": "t1",
            "provider_account_name": "orbit-tavily",
            "base_api_url": "https://api.tavily.com",
        },
        {
            "provider": "custom_api",
            "id": "c9",
            "provider_account_name": "something-else",
            "base_api_url": "https://api.tavily.com",
        },
        {
            "provider": "custom_api",
            "id": "c8",
            "provider_account_name": "orbit-tavily",
            "base_api_url": "https://elsewhere.example",
        },
    ]
}


class Gateway(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str, dict[str, str], bytes]]] = []

    def do_GET(self) -> None:
        self.answer()

    def do_POST(self) -> None:
        self.answer()

    def answer(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.seen.append((self.command, self.path, dict(self.headers), body))
        sent = json.dumps(LIST if self.path.endswith("/list") else {"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(sent)))
        self.end_headers()
        self.wfile.write(sent)

    def log_message(self, format: str, *args: object) -> None:
        pass


def running(server: ThreadingHTTPServer) -> str:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def forwarder() -> Generator[str]:
    Gateway.seen.clear()
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    server = serve(0, running(gateway) + "/v1/gateway")
    assert server.server_address[0] == "127.0.0.1", "it must listen on localhost only"
    yield running(server)
    for each in (server, gateway):
        each.shutdown()
        each.server_close()


async def call(method: str, url: str, **more: object) -> httpx.Response:
    async with httpx.AsyncClient() as client:
        return await client.request(method, url, **more)  # type: ignore[arg-type]


async def test_only_gemini_and_pinecone_are_passed_on(forwarder: str) -> None:
    done = await call(
        "POST",
        f"{forwarder}/gemini/g1/v1beta/interactions?x=1",
        content=b'{"a":1}',
        headers={"Content-Type": "application/json", "Authorization": "Bearer nope"},
    )
    assert done.json() == {"ok": True}
    method, path, headers, body = Gateway.seen[-1]
    assert (method, path, body) == (
        "POST",
        "/v1/gateway/gemini/g1/v1beta/interactions?x=1",
        b'{"a":1}',
    )
    assert "Authorization" not in headers
    assert (await call("GET", f"{forwarder}/pinecone/p1/indexes")).status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/box/b1/files",
        "/box/b1/2.0/users/me",
        "/box/b1/2.0/folders/1",
        "/box/b1/2.0/files/1",
        "/box/b1/2.0/collaborations",
        "/gemini/other-id/x",
        "/gemini/g1/../../box/b1/x",
        "/gemini/g1/%2e%2e/%2e%2e/box/b1/x",
        "/gemini",
        "/custom_api/c9/search",
        "/custom_api/c8/search",
        "/",
    ],
)
async def test_everything_else_is_refused(forwarder: str, path: str) -> None:
    reader, writer = await asyncio.open_connection("127.0.0.1", int(forwarder.rsplit(":", 1)[1]))
    writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
    status = await reader.readline()
    writer.close()
    assert b"403" in status
    assert not [s for s in Gateway.seen if not s[1].endswith("/list")]


async def test_the_list_shows_only_what_is_passed_on(forwarder: str) -> None:
    listed = (await call("GET", f"{forwarder}/list")).json()
    assert [c["id"] for c in listed["connections"]] == ["g1", "p1", "b1", "t1"]


async def test_the_search_connector_is_passed_on(forwarder: str) -> None:
    done = await call("POST", f"{forwarder}/custom_api/t1/search", content=b"{}")
    assert done.status_code == 200
    assert Gateway.seen[-1][1] == "/v1/gateway/custom_api/t1/search"


async def test_the_search_connector_is_found_by_its_name(forwarder: str) -> None:
    async with httpx.AsyncClient() as http:
        found = await listed(http, forwarder)
    assert found["orbit-tavily"] == f"{forwarder}/custom_api/t1"
    assert "custom_api" not in found


async def test_one_named_connection_can_be_let_through_and_no_other() -> None:
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    server = serve(0, running(gateway) + "/v1/gateway", extra="custom_api/c1")
    url = running(server)
    try:
        assert (await call("GET", f"{url}/custom_api/c1/v1/models")).status_code == 200
        assert (await call("GET", f"{url}/custom_api/c2/v1/models")).status_code == 403
        assert (await call("GET", f"{url}/custom_api/c1/%2e%2e/box")).status_code == 403
    finally:
        for each in (server, gateway):
            each.shutdown()
            each.server_close()


async def test_box_is_passed_on_only_for_what_orbit_does(forwarder: str) -> None:
    listing = await call("GET", f"{forwarder}/box/b1/2.0/folders/7/items")
    assert listing.status_code == 200
    for method in ("DELETE", "PUT", "PATCH"):
        for path in ("/2.0/files/7/content", "/2.0/files/7", "/2.0/folders/7"):
            done = await call(method, f"{forwarder}/box/b1{path}")
            assert done.status_code in (403, 501)
