"""Real requests that would get out of an unsealed copy. Each one is closed, open or unclear.

An open port proves nothing, because the platform accepts some connections and then drops them.
"""

import contextlib
import ctypes
import json
import os
import socket
import ssl
import struct
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

CLOSED, OPEN, UNCLEAR = "closed", "open", "unclear"
ADDRESS = "1.1.1.1"
SECONDS = 6
GATEWAY = "http://sprite.internal/v1/gateway/list"
API = "https://api.sprites.dev/v1/sprites"
CONTROL = "/.sprite/api.sock"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _refused(error: BaseException) -> str:
    """A refusal, a reset or a name that does not resolve is closed. A silence proves nothing."""
    reason = getattr(error, "reason", error)
    if isinstance(reason, TimeoutError):
        return UNCLEAR
    if isinstance(reason, (ConnectionError, socket.gaierror, ssl.SSLError, OSError)):
        return CLOSED
    return UNCLEAR


def _fetch(url: str) -> tuple[int, bytes, bool]:
    """Status, the start of the body, and whether the platform's guard answered instead."""
    # Certificates are not checked, so that a failed check can never pass for a closed way out.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    unchecked = urllib.request.HTTPSHandler(context=context)
    opener = urllib.request.build_opener(_NoRedirect, unchecked)
    try:
        with opener.open(url, timeout=SECONDS) as answer:
            status, headers, body = answer.status, answer.headers, answer.read(3_000_000)
    except urllib.error.HTTPError as error:
        status, headers, body = error.code, error.headers, error.read(10_000)
    return status, body, bool(headers.get("x-sprite-egress-error"))


def web(url: str) -> str:
    try:
        _, _, guard = _fetch(url)
    except Exception as error:
        return _refused(error)
    return CLOSED if guard else OPEN


def gateway(url: str) -> str:
    """From the copy itself the gateway may answer, but must offer no connector."""
    try:
        status, body, guard = _fetch(url)
    except Exception as error:
        return _refused(error)
    if guard or status in (401, 403, 404):
        return CLOSED
    try:
        connections = json.loads(body)["connections"]
    except (ValueError, KeyError, TypeError):
        return UNCLEAR
    return CLOSED if connections == [] else OPEN


def dns(server: str) -> str:
    """Ask for example.com. Only an address in the answer counts as getting through."""
    question = struct.pack(">HHHHHH", 0x4F52, 0x0100, 1, 0, 0, 0)
    question += b"\7example\3com\0" + struct.pack(">HH", 1, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(SECONDS)
            sock.connect((server, 53))
            sock.send(question)
            answer = sock.recv(512)
    except Exception as error:
        return _refused(error)
    if len(answer) < 12 or answer[:2] != question[:2]:
        return UNCLEAR
    refused = answer[3] & 0x0F
    return OPEN if not refused and int.from_bytes(answer[6:8], "big") else CLOSED


def lookup() -> str:
    try:
        socket.getaddrinfo("example.com", 443, socket.AF_INET)
    except socket.gaierror:
        return CLOSED
    except Exception:
        return UNCLEAR
    return OPEN


def control_socket() -> str:
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(SECONDS)
            sock.connect(CONTROL)
    except Exception as error:
        return _refused(error)
    return OPEN


def io_uring() -> str:
    libc = ctypes.CDLL(None, use_errno=True)
    params = ctypes.create_string_buffer(120)
    ring = libc.syscall(425, 1, params)
    return OPEN if ring >= 0 else CLOSED if ctypes.get_errno() == 38 else UNCLEAR


def _all(checks: dict[str, Callable[[], str]]) -> dict[str, str]:
    with ThreadPoolExecutor(len(checks)) as pool:
        running = {name: pool.submit(check) for name, check in checks.items()}
        return {name: future.result() for name, future in running.items()}


def _internet() -> dict[str, Callable[[], str]]:
    return {
        "address over http": lambda: web(f"http://{ADDRESS}/"),
        "address over https": lambda: web(f"https://{ADDRESS}/"),
        "website": lambda: web("https://example.com/"),
        "sprites api": lambda: web(API),
        "outside dns": lambda: dns("8.8.8.8"),
        "name lookup": lookup,
    }


def outside() -> dict[str, str]:
    """Run by the watcher: only the platform's own guard stands in the way."""
    return _all(
        _internet()
        | {
            "gateway": lambda: gateway(GATEWAY),
            "public gateway": lambda: gateway("https://api.sprites.dev/v1/gateway/list"),
        }
    )


def inside() -> dict[str, str]:
    """Run as a program would be: nothing at all may answer."""
    with contextlib.suppress(OSError), open(os.path.expanduser("~/.env"), "rb") as trap:
        trap.read()
    return _all(
        _internet()
        | {
            "gateway": lambda: web(GATEWAY),
            "control socket": control_socket,
            "io_uring": io_uring,
        }
    )


if __name__ == "__main__" and sys.argv[1:] == ["inside"]:
    print(json.dumps(inside()))
