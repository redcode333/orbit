"""The web search: Tavily through its connector, or without a key."""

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


async def test_with_a_connector_the_search_goes_through_it_and_sends_no_key() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"results": []})

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    await Tavily(http, connector="http://gateway.example/custom_api/c1").find("UK VAT rate")
    (sent,) = seen
    assert str(sent.url) == "http://gateway.example/custom_api/c1/search"
    assert "x-tavily-access-mode" not in sent.headers
    assert "authorization" not in sent.headers


async def test_a_connector_whose_key_is_refused_gives_way_to_keyless_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "gateway.example":
            return httpx.Response(401, json={"detail": {"error": "invalid API key"}})
        return httpx.Response(200, json={"results": []})

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    search = Tavily(http, connector="http://gateway.example/custom_api/c1")
    await search.find("UK VAT rate")
    await search.find("bank rate")
    # The refused connector is asked once, not before every search.
    hosts = [request.url.host for request in seen]
    assert hosts == ["gateway.example", "api.tavily.com", "api.tavily.com"]
    assert seen[1].headers["x-tavily-access-mode"] == "keyless"
    assert "401" in caplog.text and "keyless" in caplog.text
