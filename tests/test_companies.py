"""The other companies' adapters against replies shaped as their documentation shows them."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import httpx2
import pytest
from pydantic import BaseModel

from orbit.brain.claude import Claude
from orbit.brain.companies import COMPANIES, choose
from orbit.brain.openai import OpenAI
from orbit.brain.openrouter import OpenRouter
from orbit.brain.provider import Ask, ProviderError, TooBusy


class Shape(BaseModel):
    answer: int


def ask(model: str, **more: Any) -> Ask:
    return Ask(model=model, system="be brief", prompt="2+2?", thinking="low", **more)


Reply = tuple[int, dict[str, Any]]


def plain(kind: type[OpenAI | OpenRouter], reply: Reply) -> tuple[Any, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append({"path": request.url.path, "body": json.loads(request.content or b"{}")})
        return httpx.Response(reply[0], json=reply[1])

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return kind("http://gw/x/1", http), seen


def claude(answer: Callable[[], Reply]) -> tuple[Claude, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        seen.append({"path": request.url.path, "body": json.loads(request.content or b"{}")})
        status, body = answer()
        return httpx2.Response(status, json=body)

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
    return Claude("http://gw/anthropic/1", http), seen


def message(*content: dict[str, Any], stop: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": list(content),
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7},
    }


async def test_claude_sends_effort_and_schema_and_reads_the_answer() -> None:
    provider, seen = claude(lambda: (200, message({"type": "text", "text": '{"answer": 4}'})))
    raw = await provider.send(ask("claude-opus-5-6", schema_=Shape.model_json_schema()))
    assert (raw.text, raw.input_tokens, raw.output_tokens) == ('{"answer": 4}', 11, 7)
    body = seen[0]["body"]
    assert seen[0]["path"] == "/anthropic/1/v1/messages" and body["system"] == "be brief"
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert body["fallbacks"] == "default" and "thinking" not in body


async def test_claude_search_keeps_the_links() -> None:
    result = {
        "type": "web_search_result",
        "url": "https://example.org/a",
        "title": "A",
        "encrypted_content": "x",
    }
    block = {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [result]}
    provider, seen = claude(lambda: (200, message(block, {"type": "text", "text": "four"})))
    raw = await provider.send(ask("claude-haiku-5-5", search=True))
    assert [s.url for s in raw.sources] == ["https://example.org/a"]
    body = seen[0]["body"]
    assert body["tools"][0]["type"] == "web_search_20250305" and "fallbacks" not in body


async def test_claude_busy_and_refused_are_told_apart() -> None:
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
    provider, seen = claude(lambda: (529, error))
    with pytest.raises(TooBusy):
        await provider.send(ask("claude-opus-5-6"))
    assert len(seen) == 1
    provider, _ = claude(lambda: (200, message(stop="refusal")))
    with pytest.raises(ProviderError, match="refusal"):
        await provider.send(ask("claude-opus-5-6"))


async def test_openai_reads_text_links_and_tokens() -> None:
    link = {"type": "url_citation", "url": "https://example.org/b", "title": "B"}
    part = {"type": "output_text", "text": "four", "annotations": [link]}
    reply = {
        "status": "completed",
        "output": [{"type": "web_search_call"}, {"type": "message", "content": [part]}],
        "usage": {"input_tokens": 9, "output_tokens": 3},
    }
    provider, seen = plain(OpenAI, (200, reply))
    raw = await provider.send(ask("gpt-6.2-sol", search=True, schema_=Shape.model_json_schema()))
    assert (raw.text, raw.input_tokens, raw.sources[0].url) == ("four", 9, link["url"])
    body = seen[0]["body"]
    assert seen[0]["path"] == "/x/1/v1/responses" and body["reasoning"] == {"effort": "low"}
    assert body["text"]["format"]["type"] == "json_schema" and body["tools"]


async def test_openrouter_reads_text_links_and_tokens() -> None:
    link = {"type": "url_citation", "url_citation": {"url": "https://example.org/c"}}
    choice = {"finish_reason": "stop", "message": {"content": "four", "annotations": [link]}}
    reply = {"choices": [choice], "usage": {"prompt_tokens": 8, "completion_tokens": 2}}
    provider, seen = plain(OpenRouter, (200, reply))
    raw = await provider.send(ask("openai/gpt-6.2-sol", search=True))
    assert (raw.text, raw.output_tokens, raw.sources[0].url) == (
        "four",
        2,
        "https://example.org/c",
    )
    assert seen[0]["body"]["messages"][0] == {"role": "system", "content": "be brief"}


async def test_a_spent_balance_is_not_waited_for() -> None:
    error = {"error": {"code": "insufficient_quota", "message": "no credit"}}
    provider, _ = plain(OpenAI, (429, error))
    with pytest.raises(ProviderError) as said:
        await provider.send(ask("gpt-6.2-sol"))
    assert not isinstance(said.value, TooBusy)
    provider, _ = plain(OpenRouter, (200, {"error": {"code": 429, "message": "slow down"}}))
    with pytest.raises(TooBusy):
        await provider.send(ask("openai/gpt-6.2-sol"))


def test_any_one_company_is_enough() -> None:
    for name, (catalog, _) in COMPANIES.items():
        assert choose({name: "u", "pinecone": "p"}, "g") == (name, "u")
        assert all(catalog.find(model) for model in catalog.defaults.values())
    assert choose({}, "g", "anthropic", "anthropic/c1") == ("anthropic", "g/anthropic/c1")
    with pytest.raises(ValueError, match="no brain"):
        choose({"pinecone": "p"}, "g")
