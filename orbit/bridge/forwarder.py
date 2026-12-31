"""Runs inside orbit-dev. Passes model, search and Pinecone calls to Fly's gateway, no others.

It listens on localhost, so the only way in is the Sprites port proxy, which needs a token.
Standard library only, because it runs on the Sprite's own Python.
"""

import json
import re
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote

GATEWAY = "http://sprite.internal/v1/gateway"
ALLOWED = ("gemini", "anthropic", "openrouter", "openai", "pinecone", "box", "deepgram", "github")
# The one custom connector let through, by its name and the only host it may point at.
SEARCH = "orbit-tavily"
SEARCH_HOST = "https://api.tavily.com"
# Everything else, an Authorization header included, is dropped.
PASSED = (
    "content-type",
    "accept",
    "x-pinecone-api-version",
    "api-revision",
    "anthropic-version",
    "anthropic-beta",
)
MOST = 25_000_000
# All that is passed on to Box: list a folder, download, make a folder, upload a new file. Nothing
# that deletes, shares or changes.
# And to Deepgram: words from speech, and speech from words.
DEEPGRAM = (("POST", r"/v1/listen"), ("POST", r"/v1/speak"))
# And to GitHub: search, read, and what opening a pull request takes. Never merge or delete.
NAME = r"/repos/[\w.-]+/[\w.-]+"
GITHUB = (
    ("GET", r"/search/code"),
    ("GET", NAME),
    ("GET", NAME + r"/contents/[^?]+"),
    ("GET", NAME + r"/git/ref/heads/[^?]+"),
    ("POST", NAME + r"/git/refs"),
    ("PUT", NAME + r"/contents/[^?]+"),
    ("POST", NAME + r"/pulls"),
)
BOX = (
    ("GET", r"/2\.0/folders/\d+/items"),
    ("GET", r"/2\.0/files/\d+/content"),
    ("POST", r"/2\.0/folders"),
    ("POST", r"/upload/files/content"),
)


def connections(gateway: str) -> list[dict[str, Any]]:
    with urllib.request.urlopen(f"{gateway}/list", timeout=20) as answer:
        found = json.load(answer)["connections"]
    return [c for c in found if c["provider"] in ALLOWED or name(c) == SEARCH]


def name(connection: dict[str, Any]) -> str:
    """What a connection is known by: its provider, or for the search connector its own name."""
    if (
        connection["provider"] == "custom_api"
        and connection.get("provider_account_name") == SEARCH
        and str(connection.get("base_api_url", "")).rstrip("/") == SEARCH_HOST
    ):
        return SEARCH
    return str(connection["provider"])


class Forwarder(BaseHTTPRequestHandler):
    gateway = GATEWAY
    # A connection the owner named that the gateway's list leaves out.
    extra = ""
    # Keeps the connection, so that the port proxy opens one relay and not one per call.
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        self._pass_on()

    def do_POST(self) -> None:
        self._pass_on()

    def do_PATCH(self) -> None:
        self._pass_on()

    def do_DELETE(self) -> None:
        self._pass_on()

    def _pass_on(self) -> None:
        try:
            if self.path == "/list":
                listed = json.dumps({"connections": connections(self.gateway)}).encode()
                self._send(200, "application/json", listed)
                return
            if not self._allowed():
                self._send(403, "text/plain", b"not passed on")
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > MOST:
                self._send(413, "text/plain", b"too large")
                return
            request = urllib.request.Request(
                self.gateway + self.path,
                data=self.rfile.read(length) if length else None,
                method=self.command,
                headers={k: v for k, v in self.headers.items() if k.lower() in PASSED},
            )
            try:
                with urllib.request.urlopen(request, timeout=180) as answer:
                    self._relay(answer.status, answer)
            except urllib.error.HTTPError as error:
                self._relay(error.code, error)
        except OSError as error:
            self._send(502, "text/plain", type(error).__name__.encode())

    def _allowed(self) -> bool:
        path = self.path.split("?", 1)[0]
        # A dot segment, plain or encoded, could climb into another connector.
        if any(part in (".", "..") for part in unquote(path).replace("\\", "/").split("/")):
            return False
        parts = path.split("/")
        if len(parts) < 4:
            return False
        if only := {"box": BOX, "deepgram": DEEPGRAM, "github": GITHUB}.get(parts[1]):
            rest = "/" + "/".join(parts[3:])
            if not any(self.command == m and re.fullmatch(p, rest) for m, p in only):
                return False
        if self.extra and f"{parts[1]}/{parts[2]}" == self.extra:
            return True
        ids = {(c["provider"], c["id"]) for c in connections(self.gateway)}
        return (parts[1], parts[2]) in ids

    def _relay(self, status: int, answer: Any) -> None:
        headers = answer.headers
        self._send(
            status,
            headers.get("Content-Type", "application/octet-stream"),
            answer.read(MOST),
            headers.get("Retry-After"),
        )

    def _send(self, status: int, kind: str, body: bytes, retry: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        if retry:
            self.send_header("Retry-After", retry)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def serve(port: int, gateway: str = GATEWAY, extra: str = "") -> ThreadingHTTPServer:
    handler = type("Bound", (Forwarder,), {"gateway": gateway, "extra": extra})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


if __name__ == "__main__":
    serve(int(sys.argv[1]), extra="".join(sys.argv[2:])).serve_forever()
