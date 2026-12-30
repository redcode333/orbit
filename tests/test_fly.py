import json
from collections.abc import Callable

import httpx
import pytest

from orbit.lab.fly import FlyClient, FlyError

TOKEN = "fm2_secret-token-value"
PREFIX = "lab2-orbit-"


class Server:
    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []
        self.waits: list[float] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    def client(self) -> FlyClient:
        return FlyClient(
            TOKEN, PREFIX, transport=httpx.MockTransport(self.handle), sleep=self.sleep
        )


def stream(*events: object) -> httpx.Response:
    return httpx.Response(200, text="\n".join(json.dumps(event) for event in events))


FORKED = {"type": "fork", "sprite": {"name": "lab2-orbit-a"}}


async def test_every_request_names_the_api_version() -> None:
    server = Server(httpx.Response(200, json={"sprites": [], "has_more": False}))
    await server.client().list_names()
    assert server.requests[0].headers["Sprites-Api-Version"] == "2026-12-01"


async def test_listing_follows_pages_and_skips_sprites_being_deleted() -> None:
    first = {
        "sprites": [{"name": "lab2-orbit-a", "status": "warm"}],
        "has_more": True,
        "next_continuation_token": "more",
    }
    second = {
        "sprites": [
            {"name": "lab2-orbit-b", "status": "deleting"},
            {"name": "orbit", "status": "running"},
        ],
        "has_more": False,
    }
    server = Server(httpx.Response(200, json=first), httpx.Response(200, json=second))
    assert await server.client().list_names() == ["lab2-orbit-a"]
    assert server.requests[1].url.params["continuation_token"] == "more"


async def test_a_rate_limit_is_waited_out_for_as_long_as_it_asks() -> None:
    server = Server(httpx.Response(429, headers={"Retry-After": "7"}), stream(FORKED))
    await server.client().fork("lab2-orbit-golden", "sealed", "lab2-orbit-a")
    assert server.waits == [7]


async def test_a_busy_source_inside_the_stream_is_retried() -> None:
    busy = {"type": "error", "error": {"code": "fork_source_busy", "message": "busy"}}
    server = Server(stream(busy), stream(FORKED))
    await server.client().fork("lab2-orbit-golden", "sealed", "lab2-orbit-a")
    assert len(server.requests) == 2
    assert json.loads(server.requests[1].content)["ephemeral_disk"] is True


async def test_an_error_in_the_stream_is_an_error_even_with_status_200() -> None:
    failed = {"type": "error", "error": {"code": "exec_timeout", "message": "too slow"}}
    server = Server(stream({"type": "accepted"}, failed))
    with pytest.raises(FlyError, match="exec_timeout"):
        await server.client().run("lab2-orbit-a", ["true"], 5)


async def test_a_lost_connection_does_not_run_a_command_twice() -> None:
    server = Server(httpx.ReadError("lost"), stream())
    with pytest.raises(FlyError):
        await server.client().run("lab2-orbit-a", ["true"], 5)
    assert len(server.requests) == 1


async def test_a_lost_connection_is_retried_for_a_delete() -> None:
    server = Server(httpx.ConnectError("down"), httpx.Response(204))
    await server.client().delete("lab2-orbit-a")
    assert len(server.requests) == 2


async def test_deleting_what_is_already_gone_is_fine() -> None:
    server = Server(httpx.Response(404, json={"error": "sprite not found", "code": "not_found"}))
    await server.client().delete("lab2-orbit-a")


async def test_the_token_never_shows_in_an_error() -> None:
    echoed = httpx.Response(403, json={"error": f"bad token {TOKEN}"})
    server = Server(echoed)
    with pytest.raises(FlyError) as caught:
        await server.client().run("lab2-orbit-a", ["true"], 5)
    assert TOKEN not in str(caught.value) and TOKEN not in repr(caught.value)
    assert TOKEN not in repr(server.client())
    assert caught.value.__cause__ is None and caught.value.__context__ is None


Call = Callable[[FlyClient], object]


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.delete("orbit"),
        lambda c: c.create("lab-orbit-golden"),
        lambda c: c.run("orbit", ["true"], 5),
        lambda c: c.write("lab-orbit-golden", "/tmp/x", b""),
        lambda c: c.seal("orbit"),
        lambda c: c.fork("lab-orbit-golden", "sealed", "lab2-orbit-a"),
        lambda c: c.fork("lab2-orbit-golden", "sealed", "orbit-copy"),
    ],
)
async def test_a_sprite_outside_the_prefix_is_never_touched(call: Call) -> None:
    server = Server()
    with pytest.raises(FlyError, match="outside"):
        await call(server.client())  # type: ignore[misc]
    assert not server.requests
