"""Claude through a Fly connector, which holds the key. Not tested live yet.

Written from the Messages API documentation, read 2026-12-30.
"""

import base64
from datetime import date
from typing import Any, cast

import anthropic
import httpx2
from anthropic.types.beta import BetaContentBlock, BetaMessage

from orbit.brain.catalog import Catalog, Model, Price
from orbit.brain.provider import Ask, ProviderError, Raw, Source, TooBusy
from orbit.brain.web import BUSY, SECONDS

_LEVELS = ("low", "medium", "high", "xhigh", "max")


def _priced(input: float, output: float) -> tuple[Price, ...]:
    return (Price(since=date(2026, 1, 1), input=input, output=output),)


OPUS = "claude-opus-5-6"
SONNET = "claude-sonnet-5-6"
HAIKU = "claude-haiku-5-5"
CATALOG = Catalog(
    models=(
        Model(name=OPUS, levels=_LEVELS, prices=_priced(4.0, 20.0)),
        Model(name=SONNET, levels=_LEVELS, prices=_priced(2.0, 10.0)),
        Model(name=HAIKU, levels=_LEVELS, prices=_priced(0.10, 0.50)),
    ),
    defaults={"orbit": OPUS, "builder": OPUS, "scout": HAIKU, "breaker": HAIKU},
)
# These can decline a request, and the API can then pass it to another model by itself.
CAN_PASS_ON = (OPUS, SONNET)
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# The basic search, which every model takes and whose results come back as they are.
SEARCH = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3}
# A long search pauses and is sent back to be finished.
MOST_PAUSES = 3


class Claude:
    catalog = CATALOG

    def __init__(self, base: str, http: httpx2.AsyncClient | None = None) -> None:
        # The connector swaps in the real key. The brain does the retrying.
        self._client = anthropic.AsyncAnthropic(
            base_url=base,
            api_key="held-by-the-connector",
            max_retries=0,
            timeout=SECONDS,
            http_client=http,
        )

    async def models(self) -> list[str]:
        try:
            return [model.id async for model in self._client.models.list()]
        except anthropic.APIError as error:
            raise _sorted(error) from None

    async def send(self, ask: Ask) -> Raw:
        content: list[dict[str, Any]] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": image.mime_type,
                    "data": base64.b64encode(image.data).decode(),
                },
            }
            for image in ask.images
        ]
        content.append({"type": "text", "text": ask.prompt})
        output: dict[str, Any] = {"effort": ask.thinking}
        if ask.schema_:
            schema = anthropic.transform_schema(ask.schema_)
            output["format"] = {"type": "json_schema", "schema": schema}
        request: dict[str, Any] = {"model": ask.model, "max_tokens": 16000, "output_config": output}
        if ask.system:
            request["system"] = ask.system
        if ask.search:
            request["tools"] = [SEARCH]
        if ask.model in CAN_PASS_ON:
            request |= {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
        reply = await self._create(ask.model, messages, request)
        blocks = list(reply.content)
        used = [reply.usage.input_tokens, reply.usage.output_tokens]
        for _ in range(MOST_PAUSES):
            if reply.stop_reason != "pause_turn":
                break
            paused = {"role": "assistant", "content": blocks}
            reply = await self._create(ask.model, [messages[0], paused], request)
            blocks += reply.content
            used = [used[0] + reply.usage.input_tokens, used[1] + reply.usage.output_tokens]
        text = "".join(block.text for block in blocks if block.type == "text")
        if reply.stop_reason != "end_turn" or not text:
            raise ProviderError(f"{ask.model} gave no answer: {reply.stop_reason}")
        return Raw(
            text=text,
            sources=_sources(blocks),
            input_tokens=used[0],
            output_tokens=used[1],
        )

    async def _create(
        self, model: str, messages: list[dict[str, Any]], request: dict[str, Any]
    ) -> BetaMessage:
        # The request is built as plain data, which the SDK's typed overloads cannot follow.
        create: Any = self._client.beta.messages.create
        try:
            return cast("BetaMessage", await create(messages=messages, **request))
        except anthropic.APIError as error:
            raise _sorted(error) from None
        except ValueError:
            raise ProviderError(f"{model} did not answer in the shape asked") from None


def _sources(blocks: list[BetaContentBlock]) -> tuple[Source, ...]:
    found: dict[str, Source] = {}
    for block in blocks:
        # A failed search holds one error object where the list of results would be.
        if block.type != "web_search_tool_result" or not isinstance(block.content, list):
            continue
        for result in block.content:
            found[result.url] = Source(url=result.url, title=result.title or "")
    return tuple(found.values())


def _sorted(error: anthropic.APIError) -> ProviderError:
    if isinstance(error, anthropic.APITimeoutError):
        return TooBusy(None, f"Claude gave no answer in {SECONDS:g} seconds", slow=True)
    if not isinstance(error, anthropic.APIStatusError):
        return ProviderError(f"could not reach Claude: {type(error).__name__}")
    message = f"Claude said {error.status_code}: {error.message[:300]}"
    if error.status_code not in BUSY:
        return ProviderError(message)
    after = error.response.headers.get("retry-after", "")
    return TooBusy(float(after) if after.isdigit() else None, message)
