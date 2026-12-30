"""The web search: Tavily without a key."""

import json

import httpx
import pytest

from orbit.search import SearchError, Tavily


def tavily(reply: httpx.Response) -> tuple[Tavily, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply

    return Tavily(httpx.AsyncClient(transport=httpx.MockTransport(answer))), seen


async def test_searches_without_a_key_and_returns_the_pages() -> None:
    result = {"title": "VAT", "url": "https://a.example/vat", "content": "The rate is 20%."}
    search, seen = tavily(httpx.Response(200, json={"results": [result]}))
    (page,) = await search.find("UK VAT rate")
    assert (page.url, page.title, page.content) == (result["url"], "VAT", "The rate is 20%.")
    (sent,) = seen
    assert str(sent.url) == "https://api.tavily.com/search"
    assert sent.headers["x-tavily-access-mode"] == "keyless"
    assert "authorization" not in sent.headers
    assert json.loads(sent.content)["query"] == "UK VAT rate"


async def test_a_long_question_is_cut_to_what_tavily_takes() -> None:
    search, seen = tavily(httpx.Response(200, json={"results": []}))
    await search.find("rate " * 200)
    assert len(json.loads(seen[0].content)["query"]) <= 400


async def test_being_told_to_slow_down_is_an_error_that_says_so() -> None:
    search, _ = tavily(httpx.Response(429, json={"detail": {"error": "excessive requests"}}))
    with pytest.raises(SearchError, match=r"429.*excessive requests"):
        await search.find("anything")


async def test_nothing_that_looks_like_a_key_is_searched_for() -> None:
    search, seen = tavily(httpx.Response(200, json={"results": []}))
    with pytest.raises(SearchError):
        await search.find("who owns sk-abcdefghijklmnopqrstuvwxyz123456")
    assert not seen


async def test_a_short_wait_is_waited_out_once() -> None:
    found = {"results": [{"title": "t", "url": "https://a.example", "content": "c"}]}
    replies = [httpx.Response(429, headers={"Retry-After": "2"}), httpx.Response(200, json=found)]
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: replies.pop(0)))
    (page,) = await Tavily(http, sleep).find("anything")
    assert page.url == "https://a.example" and waited == [2]


async def test_a_long_wait_is_not_waited_for() -> None:
    search, seen = tavily(httpx.Response(429, headers={"Retry-After": "3600"}))
    with pytest.raises(SearchError, match="429"):
        await search.find("anything")
    assert len(seen) == 1
