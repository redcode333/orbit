"""OpenAI through a Fly connector, which holds the key. Not tested live yet.

Written from the Responses API guides and the pricing page, read 2026-12-30.
"""

import base64
from datetime import date
from typing import Any

import httpx

from orbit.brain.catalog import Catalog, Model, Price
from orbit.brain.provider import Ask, ProviderError, Raw, Source
from orbit.brain.web import call

_LEVELS = ("low", "medium", "high", "xhigh", "max")


def _priced(input: float, output: float) -> tuple[Price, ...]:
    return (Price(since=date(2026, 1, 1), input=input, output=output),)


SOL = "gpt-6.2-sol"
TERRA = "gpt-6.1-terra"
LUNA = "gpt-6-luna"
CATALOG = Catalog(
    models=(
        Model(name=SOL, levels=_LEVELS, prices=_priced(2.0, 10.0)),
        Model(name=TERRA, levels=("none", *_LEVELS), prices=_priced(1.0, 5.0)),
        Model(name=LUNA, levels=("none", *_LEVELS), prices=_priced(0.10, 0.50)),
    ),
    defaults={"orbit": SOL, "builder": SOL, "scout": LUNA, "breaker": LUNA},
)


class OpenAI:
    catalog = CATALOG

    def __init__(self, base: str, http: httpx.AsyncClient) -> None:
        self.base = base.rstrip("/")
        self._http = http

    async def models(self) -> list[str]:
        found = await call(self._http, "OpenAI", "GET", f"{self.base}/v1/models")
        return [model["id"] for model in found.get("data", [])]

    async def send(self, ask: Ask) -> Raw:
        content: list[dict[str, Any]] = [{"type": "input_text", "text": ask.prompt}]
        content += [
            {
                "type": "input_image",
                "image_url": f"data:{image.mime_type};base64,"
                + base64.b64encode(image.data).decode(),
            }
            for image in ask.images
        ]
        body: dict[str, Any] = {
            "model": ask.model,
            "input": [{"role": "user", "content": content}],
            "reasoning": {"effort": ask.thinking},
            # Nothing is kept on their side.
            "store": False,
        }
        if ask.system:
            body["instructions"] = ask.system
        if ask.schema_:
            # Not strict: strict mode refuses schemas with optional fields. Orbit checks the answer.
            body["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": "answer",
                    "schema": ask.schema_,
                    "strict": False,
                }
            }
        if ask.search:
            body["tools"] = [{"type": "web_search"}]
        url = f"{self.base}/v1/responses"
        found = await call(self._http, "OpenAI", "POST", url, json=body)
        parts = [
            part
            for item in found.get("output", [])
            if item.get("type") == "message"
            for part in item.get("content", [])
            if part.get("type") == "output_text"
        ]
        text = "".join(part["text"] for part in parts)
        status = found.get("status")
        if status != "completed" or not text:
            why = found.get("incomplete_details") or status
            raise ProviderError(f"{ask.model} gave no answer: {why}")
        links = {
            note["url"]: Source(url=note["url"], title=note.get("title", ""))
            for part in parts
            for note in part.get("annotations", [])
            if note.get("type") == "url_citation"
        }
        usage = found.get("usage", {})
        return Raw(
            text=text,
            sources=tuple(links.values()),
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
        )
