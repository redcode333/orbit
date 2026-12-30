import json
from collections.abc import Callable

import httpx
import pytest

from orbit.memory.pinecone import Pinecone
from orbit.memory.record import Kind, MemoryDown, Record

BASE = "http://bridge/pinecone/abc"
AT = "/pinecone/abc/indexes/orbit-memory/namespaces/ns/documents"


def record(text: str, record_id: str) -> Record:
    made = Record.new(text=text, kind=Kind.LESSONS, job_id="j", source="t", proven=True)
    return made.model_copy(update={"id": record_id})


def match(made: Record, score: float) -> dict[str, object]:
    fields = made.model_dump(exclude={"id"}, exclude_none=True)
    return {"_id": made.id, "_score": score, **fields}


def pinecone(
    handle: Callable[[httpx.Request], httpx.Response],
) -> tuple[Pinecone, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record_it(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handle(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(record_it))
    return Pinecone(BASE, client), seen


async def test_search_joins_meaning_and_words_and_drops_what_does_not_fit() -> None:
    both = record("chicken is for meat eaters", "both")
    meaning = record("vegetarians pay nothing for flesh", "meaning")
    unrelated = record("the printer is out of ink", "weak")
    words_only = record("chicken soup recipe", "words")

    def handle(request: httpx.Request) -> httpx.Response:
        kind = json.loads(request.content)["score_by"][0]["type"]
        found = {
            "embed": [match(meaning, 0.5), match(both, 0.4), match(unrelated, 0.01)],
            "text": [match(both, 2.0), match(words_only, 1.0), match(unrelated, 0.5)],
        }[kind]
        return httpx.Response(200, json={"matches": found})

    memory, seen = pinecone(handle)
    found = await memory.search("ns", "who pays for the chicken", 3)
    assert [r.id for r in found] == ["both", "meaning", "words"]
    assert found[0] == both
    assert {r.url.path for r in seen} == {f"{AT}/search"}
    assert seen[0].headers["X-Pinecone-Api-Version"] == "2026-07"


async def test_writing_and_deleting() -> None:
    memory, seen = pinecone(lambda request: httpx.Response(202, json={}))
    await memory.upsert("ns", record("x", "one"))
    await memory.delete("ns", ["one"])
    (document,) = json.loads(seen[0].content)["documents"]
    assert document["_id"] == "one" and document["text"] == "x" and "replaces" not in document
    assert json.loads(seen[1].content) == {"ids": ["one"]}
    assert [r.url.path for r in seen] == [f"{AT}/upsert", f"{AT}/delete"]


async def test_every_record_is_listed_then_fetched() -> None:
    one, two = record("x", "one"), record("y", "two")

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path.endswith("/list"):
            if "pagination_token" in body:
                return httpx.Response(200, json={"documents": [{"_id": "two"}]})
            page = {"documents": [{"_id": "one"}], "pagination": {"next": "more"}}
            return httpx.Response(200, json=page)
        stored = {r.id: match(r, 0) for r in (one, two)}
        return httpx.Response(200, json={"documents": {i: stored[i] for i in body["ids"]}})

    memory, _ = pinecone(handle)
    assert sorted(await memory.every("ns"), key=lambda r: r.id) == [one, two]


@pytest.mark.parametrize(
    "answer",
    [httpx.Response(500, text="boom"), httpx.Response(403, json={"error": "no"})],
    ids=["broken", "refused"],
)
async def test_any_failure_means_memory_is_down(answer: httpx.Response) -> None:
    memory, _ = pinecone(lambda request: answer)
    with pytest.raises(MemoryDown):
        await memory.search("ns", "x", 3)


async def test_no_answer_at_all_means_memory_is_down() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    memory, _ = pinecone(handle)
    with pytest.raises(MemoryDown):
        await memory.delete("ns", ["a"])


async def test_the_index_is_made_only_if_it_is_missing() -> None:
    answers = [
        httpx.Response(404, json={}),
        httpx.Response(201, json={"status": {"ready": False}}),
        httpx.Response(200, json={"status": {"ready": True}}),
    ]
    memory, seen = pinecone(lambda request: answers.pop(0))
    await memory.ensure_index()
    created = json.loads(seen[1].content)
    assert created["name"] == "orbit-memory"
    assert created["schema"]["fields"]["text"] == {
        "type": "string",
        "full_text_search": {"language": "en"},
        "embed": {},
    }


async def test_a_passing_hiccup_is_retried() -> None:
    answers = [httpx.Response(502, text="x"), httpx.Response(202, json={})]
    memory, seen = pinecone(lambda request: answers.pop(0))
    await memory.delete("ns", ["a"])
    assert len(seen) == 2
