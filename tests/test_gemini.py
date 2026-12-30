"""The shapes here are the ones real calls through the connector returned."""

import json

import httpx
import pytest

from orbit.brain.gemini import Gemini
from orbit.brain.provider import Ask, Image, ProviderError, TooBusy

BASE = "http://bridge/gemini/abc"
ANSWER = {
    "candidates": [
        {
            "content": {
                "parts": [{"text": "hidden", "thought": True}, {"text": '{"answer": 42}'}],
                "role": "model",
            },
            "finishReason": "STOP",
            "groundingMetadata": {
                "groundingChunks": [{"web": {"uri": "https://a.example/x", "title": "A"}}]
            },
        }
    ],
    "usageMetadata": {
        "promptTokenCount": 11,
        "candidatesTokenCount": 12,
        "thoughtsTokenCount": 30,
        "totalTokenCount": 53,
    },
}


def gemini(*answers: httpx.Response) -> tuple[Gemini, list[httpx.Request]]:
    seen: list[httpx.Request] = []
    queue = list(answers)

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return queue.pop(0)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return Gemini(BASE, client), seen


def ask(**more: object) -> Ask:
    return Ask.model_validate(
        {"model": "gemini-3.8-flash", "system": "s", "prompt": "p", "thinking": "low", **more}
    )


async def test_the_request_and_the_answer() -> None:
    provider, seen = gemini(httpx.Response(200, json=ANSWER))
    raw = await provider.send(
        ask(schema_={"type": "object"}, images=[Image(mime_type="image/png", data=b"x")])
    )
    assert str(seen[0].url) == f"{BASE}/v1beta/models/gemini-3.8-flash:generateContent"
    body = json.loads(seen[0].content)
    assert body["contents"][0]["parts"][0] == {"text": "p"}
    assert body["contents"][0]["parts"][1]["inlineData"] == {
        "mimeType": "image/png",
        "data": "eA==",
    }
    assert body["systemInstruction"] == {"parts": [{"text": "s"}]}
    assert body["generationConfig"] == {
        "thinkingConfig": {"thinkingLevel": "low"},
        "responseMimeType": "application/json",
        "responseJsonSchema": {"type": "object"},
    }
    assert "tools" not in body and "authorization" not in seen[0].headers
    assert raw.text == '{"answer": 42}'
    assert (raw.input_tokens, raw.output_tokens) == (11, 42)
    assert [(s.url, s.title) for s in raw.sources] == [("https://a.example/x", "A")]


async def test_search_asks_for_the_search_tool() -> None:
    provider, seen = gemini(httpx.Response(200, json=ANSWER))
    await provider.send(ask(search=True))
    assert json.loads(seen[0].content)["tools"] == [{"google_search": {}}]


@pytest.mark.parametrize(
    ("status", "headers", "details", "wait"),
    [
        (429, {"Retry-After": "7"}, [], 7),
        (429, {}, [{"@type": "x.RetryInfo", "retryDelay": "31s"}], 31),
        (503, {}, [], None),
    ],
)
async def test_busy_is_told_apart_and_carries_the_wait(
    status: int, headers: dict[str, str], details: list[object], wait: int | None
) -> None:
    error = {"error": {"code": status, "message": "quota or demand", "details": details}}
    provider, _ = gemini(httpx.Response(status, headers=headers, json=error))
    with pytest.raises(TooBusy) as busy:
        await provider.send(ask())
    assert busy.value.wait == wait and "quota or demand" in str(busy.value)


async def test_a_refusal_is_an_error_with_its_reason() -> None:
    refusal = {"error": "endpoint is not supported by the Google Gemini connector"}
    provider, _ = gemini(httpx.Response(403, json=refusal))
    with pytest.raises(ProviderError, match="not supported"):
        await provider.send(ask())


async def test_an_empty_answer_is_an_error() -> None:
    provider, _ = gemini(httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(ProviderError, match="SAFETY"):
        await provider.send(ask())


async def test_models_are_listed_across_pages() -> None:
    provider, seen = gemini(
        httpx.Response(200, json={"models": [{"name": "models/a"}], "nextPageToken": "n"}),
        httpx.Response(200, json={"models": [{"name": "models/b"}]}),
    )
    assert await provider.models() == ["a", "b"]
    assert seen[1].url.params["pageToken"] == "n"


async def test_no_answer_in_time_counts_as_busy_and_slow() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    provider = Gemini(BASE, httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    with pytest.raises(TooBusy) as busy:
        await provider.send(ask())
    assert busy.value.slow


async def test_the_gateway_giving_up_counts_as_slow() -> None:
    gave_up = {"error": {"code": "operation_timeout", "message": "Operation timed out."}}
    provider, _ = gemini(httpx.Response(502, json=gave_up))
    with pytest.raises(TooBusy) as busy:
        await provider.send(ask())
    assert busy.value.slow
