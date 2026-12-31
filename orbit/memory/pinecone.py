"""Memory on Pinecone's Documents API: one index, searched by meaning and by exact words.

Pinecone makes the embeddings. A fused score only says where something ranked, not whether it fits,
so the two searches are made apart, weak matches are dropped and the ranks are joined here.
"""

import asyncio
from collections.abc import Sequence
from typing import Any

import httpx

from orbit.memory.local import words
from orbit.memory.record import MemoryDown, Record

VERSION = "2026-07"
INDEX = "orbit-memory"
# A match by meaning below this is not about the same thing.
CLOSE_ENOUGH = 0.2
# Refusals that usually pass, and how long to leave between tries.
PASSING = (429, 502, 503, 504)
WAITS = (0.5, 2.0)
SCHEMA = {
    "fields": {"text": {"type": "string", "full_text_search": {"language": "en"}, "embed": {}}}
}


def _record(found: dict[str, Any]) -> Record:
    fields = {k: v for k, v in found.items() if k in Record.model_fields}
    return Record.model_validate({**fields, "id": found["_id"]})


class Pinecone:
    kind = "Pinecone, Documents API"

    def __init__(self, base: str, http: httpx.AsyncClient, index: str = INDEX) -> None:
        self.base = base.rstrip("/")
        self.index = index
        self._http = http

    async def ensure_index(self) -> None:
        path = f"/indexes/{self.index}"
        found = await self._call("GET", path, missing_is_none=True)
        if found is None:
            await self._call("POST", "/indexes", json={"name": self.index, "schema": SCHEMA})
        for _ in range(60):
            if found and found["status"]["ready"]:
                return
            await asyncio.sleep(2 if found else 0)
            found = await self._call("GET", path)
        raise MemoryDown("the index did not become ready")

    async def upsert(self, space: str, record: Record) -> None:
        unset = {"id"} if record.about else {"id", "about"}
        document = record.model_dump(exclude=unset, exclude_none=True)
        body = {"documents": [{"_id": record.id, **document}]}
        await self._documents(space, "upsert", body)

    async def search(self, space: str, query: str, top: int) -> list[Record]:
        def request(how: str) -> dict[str, Any]:
            return {
                "top_k": top * 2,
                "score_by": [{"type": how, "fields": ["text"], "query": query}],
                "include_fields": ["*"],
            }

        meaning, exact = await asyncio.gather(
            self._documents(space, "search", request("embed")),
            self._documents(space, "search", request("text")),
        )
        asked = words(query)
        close = [m for m in meaning["matches"] if m["_score"] >= CLOSE_ENOUGH]
        # Word search also matches "the" and "a", so a real word has to be shared.
        shared = [m for m in exact["matches"] if asked & words(m["text"])]
        ranks: dict[str, float] = {}
        records: dict[str, Record] = {}
        for found in (close, shared):
            for place, match in enumerate(found):
                ranks[match["_id"]] = ranks.get(match["_id"], 0) + 1 / (60 + place)
                records[match["_id"]] = _record(match)
        best = sorted(ranks, key=lambda record_id: -ranks[record_id])
        return [records[record_id] for record_id in best[:top]]

    async def every(self, space: str) -> list[Record]:
        records: list[Record] = []
        page: dict[str, Any] = {"limit": 100}
        while True:
            listed = await self._documents(space, "list", page)
            if ids := [document["_id"] for document in listed["documents"]]:
                body = {"ids": ids, "include_fields": ["*"]}
                fetched = await self._documents(space, "fetch", body)
                records += [_record(found) for found in fetched["documents"].values()]
            if not (following := listed.get("pagination", {}).get("next")):
                return records
            page["pagination_token"] = following

    async def delete(self, space: str, ids: Sequence[str]) -> None:
        await self._documents(space, "delete", {"ids": list(ids)})

    async def _documents(self, space: str, what: str, body: dict[str, Any]) -> dict[str, Any]:
        path = f"/indexes/{self.index}/namespaces/{space}/documents/{what}"
        found = await self._call("POST", path, json=body)
        assert found is not None
        return found

    async def _call(
        self, method: str, path: str, *, missing_is_none: bool = False, **request: Any
    ) -> dict[str, Any] | None:
        headers = {"X-Pinecone-Api-Version": VERSION}
        url = self.base + path
        try:
            response = await self._http.request(method, url, headers=headers, timeout=30, **request)
            # Writes carry their ids, so sending one again changes nothing.
            for wait in WAITS:
                if response.status_code not in PASSING:
                    break
                await asyncio.sleep(wait)
                response = await self._http.request(
                    method, url, headers=headers, timeout=30, **request
                )
            if missing_is_none and response.status_code == 404:
                return None
            if response.is_error:
                raise MemoryDown(f"Pinecone said {response.status_code}: {response.text[:200]}")
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise MemoryDown(f"could not reach Pinecone: {type(error).__name__}") from None
