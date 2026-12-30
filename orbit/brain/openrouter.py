"""OpenRouter through a Fly connector, which holds the key. Not tested live yet.

Written from its chat completions reference, read 2026-12-30. Prices are the makers' list prices.
"""

import base64
from typing import Any, cast

import httpx

from orbit.brain import openai
from orbit.brain.catalog import Catalog, Model
from orbit.brain.provider import Ask, ProviderError, Raw, Source
from orbit.brain.web import call


def _through(model: Model) -> Model:
    return model.model_copy(update={"name": f"openai/{model.name}"})


CATALOG = Catalog(
    models=tuple(_through(model) for model in openai.CATALOG.models),
    defaults={role: f"openai/{name}" for role, name in openai.CATALOG.defaults.items()},
)


class OpenRouter:
    catalog = CATALOG

    def __init__(self, base: str, http: httpx.AsyncClient) -> None:
        self.base = base.rstrip("/")
        self._http = http

    async def models(self) -> list[str]:
        found = await call(self._http, "OpenRouter", "GET", f"{self.base}/v1/models")
        return [model["id"] for model in found.get("data", [])]

    async def send(self, ask: Ask) -> Raw:
        content: list[dict[str, Any]] = [{"type": "text", "text": ask.prompt}]
        content += [
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{image.mime_type};base64," + base64.b64encode(image.data).decode()
                },
            }
            for image in ask.images
        ]
        messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
        if ask.system:
            messages.insert(0, {"role": "system", "content": ask.system})
        body: dict[str, Any] = {
            "model": ask.model,
            "messages": messages,
            "reasoning": {"effort": ask.thinking},
        }
        if ask.schema_:
            schema = {"name": "answer", "schema": ask.schema_, "strict": False}
            body["response_format"] = {"type": "json_schema", "json_schema": schema}
        if ask.search:
            body["tools"] = [{"type": "openrouter:web_search"}]
        url = f"{self.base}/v1/chat/completions"
        found = await call(self._http, "OpenRouter", "POST", url, json=body)
        choices = cast("list[dict[str, Any]]", found.get("choices") or [{}])
        choice = choices[0]
        message = cast("dict[str, Any]", choice.get("message", {}))
        text = message.get("content")
        if not text or choice.get("finish_reason") not in ("stop", None):
            raise ProviderError(f"{ask.model} gave no answer: {choice.get('finish_reason')}")
        cited = [
            cast("dict[str, str]", note.get("url_citation", note))
            for note in cast("list[dict[str, Any]]", message.get("annotations") or [])
            if note.get("type") == "url_citation"
        ]
        links = {c["url"]: Source(url=c["url"], title=c.get("title", "")) for c in cited}
        usage = found.get("usage", {})
        return Raw(
            text=text,
            sources=tuple(links.values()),
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
        )
