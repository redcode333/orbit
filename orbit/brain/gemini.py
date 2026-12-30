"""Gemini through the Fly connector, which holds the key.

The connector passes on generateContent and not the newer Interactions API.
"""

import base64
from datetime import date
from typing import Any, cast

import httpx

from orbit.brain.catalog import Catalog, Model, Price
from orbit.brain.provider import Ask, ProviderError, Raw, Source, TooBusy

# Overloaded or over a limit: worth asking again.
BUSY = (429, 500, 502, 503, 504)
# How long an answer may take, by thinking level. Fly's gateway gives up at about 125.
SECONDS = {"minimal": 45, "low": 45, "medium": 60, "high": 120}

# Levels from the thinking guide and paid-tier prices from the pricing page, both read 2026-12-30.
_EVERY = ("minimal", "low", "medium", "high")


def _priced(since: tuple[int, int, int], input: float, output: float) -> Price:
    return Price(since=date(*since), input=input, output=output)


_FLASH_PRICES = (_priced((2026, 1, 1), 0.75, 3.75), _priced((2027, 1, 1), 1.50, 7.50))
FLASH = "gemini-3.8-flash"
MIDDLE = "gemini-3.6-flash"
LITE = "gemini-3.5-flash-lite"
CATALOG = Catalog(
    models=(
        Model(name=FLASH, levels=("low", "medium", "high"), prices=_FLASH_PRICES),
        Model(name=MIDDLE, levels=_EVERY, prices=_FLASH_PRICES),
        Model(name=LITE, levels=_EVERY, prices=(_priced((2026, 1, 1), 0.30, 2.50),)),
    ),
    defaults={"orbit": FLASH, "builder": FLASH, "scout": LITE, "breaker": LITE},
)


def _wait(response: httpx.Response, error: dict[str, Any]) -> float | None:
    if (asked := response.headers.get("Retry-After", "")).isdigit():
        return float(asked)
    for detail in error.get("details", []):
        delay = str(detail.get("retryDelay", "")).removesuffix("s")
        if delay.replace(".", "", 1).isdigit():
            return float(delay)
    return None


class Gemini:
    catalog = CATALOG

    def __init__(self, base: str, http: httpx.AsyncClient) -> None:
        self.base = base.rstrip("/")
        self._http = http

    async def models(self) -> list[str]:
        names: list[str] = []
        params: dict[str, str] = {"pageSize": "200"}
        while True:
            page = await self._call("GET", "/v1beta/models", params=params)
            names += [m["name"].removeprefix("models/") for m in page.get("models", [])]
            if not page.get("nextPageToken"):
                return names
            params["pageToken"] = page["nextPageToken"]

    async def send(self, ask: Ask) -> Raw:
        parts: list[dict[str, Any]] = [{"text": ask.prompt}]
        parts += [
            {
                "inlineData": {
                    "mimeType": image.mime_type,
                    "data": base64.b64encode(image.data).decode(),
                }
            }
            for image in ask.images
        ]
        config: dict[str, Any] = {"thinkingConfig": {"thinkingLevel": ask.thinking}}
        if ask.schema_:
            config |= {"responseMimeType": "application/json", "responseJsonSchema": ask.schema_}
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": config,
        }
        if ask.system:
            body["systemInstruction"] = {"parts": [{"text": ask.system}]}
        if ask.search:
            body["tools"] = [{"google_search": {}}]
        path = f"/v1beta/models/{ask.model}:generateContent"
        limit = SECONDS.get(ask.thinking, 60)
        found = await self._call("POST", path, limit, ask.search, json=body)
        candidates = cast("list[dict[str, Any]]", found.get("candidates") or [{}])
        candidate = candidates[0]
        text = "".join(
            part.get("text", "")
            for part in candidate.get("content", {}).get("parts", [])
            if not part.get("thought")
        )
        if not text:
            why = candidate.get("finishReason") or found.get("promptFeedback", {})
            raise ProviderError(f"{ask.model} gave no answer: {why}")
        chunks = candidate.get("groundingMetadata", {}).get("groundingChunks", [])
        usage = found.get("usageMetadata", {})
        return Raw(
            text=text,
            sources=tuple(
                Source(url=chunk["web"]["uri"], title=chunk["web"].get("title", ""))
                for chunk in chunks
                if "web" in chunk
            ),
            input_tokens=usage.get("promptTokenCount", 0),
            output_tokens=usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
        )

    async def _call(
        self,
        method: str,
        path: str,
        seconds: float = 30,
        searching: bool = False,
        **request: Any,
    ) -> dict[str, Any]:
        try:
            url = self.base + path
            response = await self._http.request(method, url, timeout=seconds, **request)
        except httpx.TimeoutException:
            raise TooBusy(None, f"no answer in {seconds:g} seconds", slow=True) from None
        except httpx.HTTPError as error:
            raise ProviderError(f"could not reach Gemini: {type(error).__name__}") from None
        try:
            found: dict[str, Any] = response.json()
        except ValueError:
            found = {"error": response.text[:200]}
        if not response.is_error:
            return found
        problem: Any = found.get("error", {})
        detail = cast(
            "dict[str, Any]", problem if isinstance(problem, dict) else {"message": problem}
        )
        message = f"Gemini said {response.status_code}: {str(detail.get('message', ''))[:300]}"
        # A refused search with no time to wait is a quota this account does not have at all.
        no_search = searching and response.status_code == 429 and _wait(response, detail) is None
        if response.status_code in BUSY and not no_search:
            slow = detail.get("code") == "operation_timeout"
            raise TooBusy(_wait(response, detail), message, slow=slow)
        raise ProviderError(message)
