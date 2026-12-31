"""Searching the web with Tavily: through a connector that holds the key, or without one.

https://docs.tavily.com/documentation/keyless
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import httpx

from orbit.memory.secrets import looks_secret
from orbit.models import Frozen

ADDRESS = "https://api.tavily.com/search"
# The longest question Tavily takes, and how much of each page is kept.
LONGEST = 400
KEPT = 800
# The longest Retry-After worth waiting for.
PATIENCE = 30
KEYLESS = {"X-Tavily-Access-Mode": "keyless"}

log = logging.getLogger("orbit")


class SearchError(Exception):
    pass


class Page(Frozen):
    title: str
    url: str
    content: str


class Search(Protocol):
    async def find(self, query: str) -> tuple[Page, ...]: ...


class Tavily:
    def __init__(
        self,
        http: httpx.AsyncClient,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        connector: str = "",
    ) -> None:
        self._http = http
        self._sleep = sleep
        # The connector adds the key on its way out, so none is ever held here.
        self._address = f"{connector}/search" if connector else ADDRESS
        self._headers = {} if connector else KEYLESS

    async def find(self, query: str) -> tuple[Page, ...]:
        if looks_secret(query):
            raise SearchError("the question looks like it holds a key, so it was not sent")
        try:
            response = await self._post(query)
            if response.status_code == 401 and self._address != ADDRESS:
                log.warning("the search connector's key was refused (401), so searching keyless")
                self._address, self._headers = ADDRESS, KEYLESS
                response = await self._post(query)
            wait = response.headers.get("Retry-After", "")
            if response.status_code == 429 and wait.isdigit() and int(wait) <= PATIENCE:
                await self._sleep(int(wait))
                response = await self._post(query)
            if response.is_error:
                said = f"Tavily said {response.status_code}: {response.text[:200]}"
                raise SearchError(said)
            results: list[dict[str, Any]] = response.json()["results"]
            return tuple(
                Page(title=r.get("title", ""), url=r["url"], content=r.get("content", "")[:KEPT])
                for r in results
            )
        except (httpx.HTTPError, ValueError, KeyError) as error:
            raise SearchError(f"could not search: {type(error).__name__}") from None

    async def _post(self, query: str) -> httpx.Response:
        return await self._http.post(
            self._address,
            headers=self._headers,
            json={"query": query[:LONGEST], "max_results": 5, "search_depth": "basic"},
            timeout=30,
        )
