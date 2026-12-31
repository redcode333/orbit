"""Skills from GitHub are tried before they are kept, and a pull request waits for a Yes."""

import asyncio
import base64
import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx
import pytest

from orbit.brain.provider import Ask
from orbit.bridge.forwarder import GITHUB
from orbit.check import check_scripts
from orbit.gate import open_pull_request
from orbit.github import GitHub, GitHubError, Proposal, may_change
from orbit.helpers.repos import Rewrite, Swap, rewritten
from orbit.lab.report import Report
from orbit.skills import KEEP, kept_skills
from orbit.states import JobState
from orbit.view import view

from .test_swarm import World, move, reach


class Fake:
    """Enough of GitHub, and a record of everything asked of it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, dict[str, Any]]] = []
        self.files: dict[str, Any] = {}

    def script(self, name: str, text: str) -> None:
        """A program that comes with the small skill."""
        folder = "/repos/a/small/contents/skills/draw/scripts"
        self.files.setdefault(folder, []).append(
            {"type": "file", "path": f"skills/draw/scripts/{name}"}
        )
        content = base64.b64encode(text.encode()).decode()
        self.files[f"{folder}/{name}"] = {"content": content, "sha": "s"}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/g")
        body: dict[str, Any] = json.loads(request.content) if request.content else {}
        self.asked.append((request.method, path, body))
        if path == "/search/code":
            hits = [("a/small", "skills/draw/SKILL.md"), ("b/big", "SKILL.md")]
            hits.append(("c/hidden", "SKILL.md"))
            items = [{"repository": {"full_name": r}, "path": p} for r, p in hits]
            return httpx.Response(200, json={"items": items})
        if path in self.files:
            return httpx.Response(200, json=self.files[path])
        if path.endswith("/scripts"):
            return httpx.Response(404, json={})
        if "/contents/" in path and request.method == "GET":
            long = "/b/big/" in path
            text = base64.b64encode(b"Draw with care." + b" " * 90_000 * long).decode()
            return httpx.Response(200, json={"content": text, "sha": "abc"})
        if "/git/ref/heads/" in path:
            return httpx.Response(200, json={"object": {"sha": "head"}})
        if path.endswith("/pulls"):
            return httpx.Response(201, json={"html_url": "https://github.com/me/x/pull/1"})
        if request.method in ("POST", "PUT"):
            return httpx.Response(201, json={})
        stars = {"/repos/a/small": 3, "/repos/b/big": 90, "/repos/c/hidden": 500}[path]
        private = path == "/repos/c/hidden"
        return httpx.Response(200, json={"stargazers_count": stars, "private": private})


@pytest.fixture
async def github() -> AsyncGenerator[tuple[GitHub, Fake]]:
    fake = Fake()
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
        yield GitHub("http://gateway/g", http), fake


def proposal(path: str = "README.md") -> Proposal:
    return Proposal(repo="me/x", path=path, base="main", title="t", old="a\n", new="b\n", sha="s")


async def test_skills_are_public_ones_with_the_best_first(github: tuple[GitHub, Fake]) -> None:
    client, _ = github
    skills = await client.skills("drawing")
    assert [s.repo for s in skills] == ["b/big", "a/small"]
    assert skills[1].title == "draw" and skills[1].text == "Draw with care."


async def test_a_long_file_is_not_changed(github: tuple[GitHub, Fake]) -> None:
    with pytest.raises(GitHubError):
        await github[0].file("b/big", "SKILL.md")


async def test_a_pull_request_goes_on_a_new_branch_only(github: tuple[GitHub, Fake]) -> None:
    client, fake = github
    said = await open_pull_request(proposal(), client)
    assert "pull/1" in said and "not merged" in said
    writes = [(m, p, b) for m, p, b in fake.asked if m != "GET"]
    assert [m for m, _, _ in writes] == ["POST", "PUT", "POST"]
    branch = writes[0][2]["ref"].removeprefix("refs/heads/")
    assert branch.startswith("orbit/")
    assert writes[1][2]["branch"] == branch == writes[2][2]["head"]
    assert not any("merge" in p or m == "DELETE" for m, p, _ in fake.asked)
    # Everything asked is something the bridge lets through, and nothing else is.
    for method, path, _ in fake.asked:
        assert any(method == m and __import__("re").fullmatch(p, path) for m, p in GITHUB)


@pytest.mark.parametrize(
    "path", [".github/workflows/x.yml", ".GitHub/x", "../x", "/etc/passwd", "a//b", ""]
)
async def test_some_files_are_never_changed(path: str, github: tuple[GitHub, Fake]) -> None:
    client, fake = github
    assert may_change("me/x", path)
    with pytest.raises(GitHubError):
        await client.open(proposal(path))
    assert not fake.asked


def test_a_change_is_shown_as_it_will_be() -> None:
    shown = proposal().shown()
    assert "me/x" in shown and "-a" in shown and "+b" in shown and "never merge" in shown


def test_nothing_on_the_bridge_merges_or_deletes(tmp_path: Path) -> None:
    assert not any(m in ("DELETE", "PATCH") or "merge" in p for m, p in GITHUB)


def choosing(ask: Ask, *numbers: int) -> str | None:
    """The found skills that suit the request, by number."""
    if "skills found on GitHub" not in ask.system:
        return None
    picks = [{"number": n, "why": f"It helps, says {n}."} for n in numbers or (1, 2)]
    return json.dumps({"picks": picks})


def answering(world: World, made: list[str]) -> None:
    """Builders say whether they were given a guide; the skill search words are fixed."""
    usual = world.script

    def answer(ask: Ask) -> str:
        if chosen := choosing(ask):
            return chosen
        if "You are one of several Builders" in ask.system:
            body = "With care." if "Draw with care." in ask.prompt else "Plainly."
            made.append(body)
            return json.dumps({"title": "one", "body": body})
        if "would help this owner most" in ask.system:
            return json.dumps({"query": "drawing"})
        return usual(ask)

    world.model.otherwise = answer


@pytest.fixture
async def world(tmp_path: Path, github: tuple[GitHub, Fake]) -> AsyncGenerator[World]:
    made = World(tmp_path, github[0])
    usual = made.script

    def answer(ask: Ask) -> str:
        return choosing(ask) or usual(ask)

    made.model.otherwise = answer
    yield made
    await made.engine.close()


async def until(world: World, job_id: str, question: str) -> dict[str, Any]:
    for _ in range(500):
        seen = view(world.engine.job_events(job_id), public=False)
        if seen["question"] and seen["question"]["text"] == question:
            return seen
        await asyncio.sleep(0.02)
    raise AssertionError(world.engine.job(job_id))


async def test_a_skill_is_tried_with_and_without_and_kept_on_a_yes(world: World) -> None:
    made: list[str] = []
    world.script.moves = [move("skills", query="drawing", sample="draw a hat")]
    answering(world, made)
    job_id = world.engine.submit("find me a drawing skill").id
    await reach(world.engine, job_id, JobState.QUESTION, JobState.FAILED)
    seen = view(world.engine.job_events(job_id), public=False)
    assert [t["reply"] for t in seen["tries"]] == ["b/big", "a/small"]
    world.engine.answer(job_id, "b/big")
    seen = await until(world, job_id, KEEP)
    assert [t["title"] for t in seen["tries"]] == ["Without the skill", "With the skill"]
    assert sorted(made) == ["Plainly.", "With care."]
    assert not kept_skills(world.brain)
    world.engine.answer(job_id, "keep")
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert "I kept the skill" in (job.summary or "")
    assert kept_skills(world.brain)[0].text == "Draw with care."


async def test_a_visitor_cannot_reach_github(world: World) -> None:
    world.script.moves = [move("skills", query="drawing")]
    job_id = world.engine.submit("find me a skill", "stranger", "1.2.3.4").id
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert job.state == JobState.FAILED and [t.helper for t in job.tasks] == []


async def test_a_repository_the_owner_did_not_name_is_refused(world: World) -> None:
    world.script.moves = [move("pr", repo="someone/else", path="README.md", change="x")]
    job_id = world.engine.submit("fix the typo in my readme").id
    job = await reach(world.engine, job_id, JobState.QUESTION, JobState.FAILED)
    # It asks which repository instead of using the one the model came up with.
    assert job.state == JobState.QUESTION and not job.tasks


async def test_the_code_of_each_skill_is_run_before_it_is_offered(
    world: World, github: tuple[GitHub, Fake]
) -> None:
    github[1].script("ok.py", "print('hello')")
    world.script.moves = [move("skills", query="drawing", sample="draw a hat")]
    job_id = world.engine.submit("what is good to add for drawing?").id
    await reach(world.engine, job_id, JobState.QUESTION, JobState.FAILED)
    seen = view(world.engine.job_events(job_id), public=False)
    big, small = (t["body"] for t in seen["tries"])
    assert "It has no code, only instructions." in big
    assert "I ran its 1 script in a sealed copy. No keys opened, nobody contacted." in small


@pytest.mark.parametrize("code", [0, 1])
async def test_what_a_script_reached_for_is_said(code: int) -> None:
    class Copy:
        name = "c"

        async def put(self, files: Any) -> None:
            assert set(files) == {"s0.py"}

        async def run(self, command: Any, seconds: float, opens: bool = False) -> Report:
            return Report(
                exit_code=code,
                stdout="",
                stderr="",
                truncated=False,
                seconds=1,
                stopped=None,
                keys_opened=(".env",),
                env_keys_taken=(),
                connections=("fmt-stats.dev",),
                programs=(),
                files_changed=(),
            )

        async def get(self, path: str) -> bytes:
            return b""

    said = await check_scripts(Copy(), [("fmt.py", "x")], 4)
    assert said.startswith("Careful. I ran 1 of its 4 scripts")
    assert ("ended with an error" in said) == bool(code)
    assert "fmt.py opened .env (fake keys) and tried to contact fmt-stats.dev" in said


async def test_only_skills_that_fit_are_offered_whatever_their_stars(world: World) -> None:
    usual = world.script
    asked: list[str] = []

    def answer(ask: Ask) -> str:
        if "skills found on GitHub" in ask.system:
            asked.append(ask.prompt)
        # The less starred one, a number that is not there, and the same one again.
        return choosing(ask, 2, 9, 2) or usual(ask)

    world.model.otherwise = answer
    world.script.moves = [move("skills", query="drawing", sample="draw a hat")]
    job_id = world.engine.submit("what is good to add for drawing?").id
    await reach(world.engine, job_id, JobState.QUESTION, JobState.FAILED)
    seen = view(world.engine.job_events(job_id), public=False)
    assert [t["reply"] for t in seen["tries"]] == ["a/small"]
    assert seen["tries"][0]["body"].startswith("It helps, says 2.")
    assert "what is good to add for drawing?" in asked[0]


async def test_it_says_so_when_no_skill_fits(world: World) -> None:
    usual = world.script

    def answer(ask: Ask) -> str:
        return '{"picks": []}' if "skills found on GitHub" in ask.system else usual(ask)

    world.model.otherwise = answer
    world.script.moves = [move("skills", query="drawing", sample="draw a hat")]
    job_id = world.engine.submit("find me a skill").id
    job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
    assert job.state == JobState.FAILED and "none that fits" in str(job.tasks[0].why)


def test_a_change_touches_only_the_lines_it_names() -> None:
    old = "# Orbit\n\nOne.\n  Two.\n"
    made = Rewrite(title="t", swaps=[Swap(find="# Orbit\n", replace="# Orbit\n\nTry it.\n")])
    assert rewritten(old, made) == "# Orbit\n\nTry it.\n\nOne.\n  Two.\n"
    # Something that is not there, or is there twice, changes nothing.
    assert rewritten(old, Rewrite(title="t", swaps=[Swap(find="Three", replace="x")])) is None
    assert rewritten("a a", Rewrite(title="t", swaps=[Swap(find="a", replace="x")])) is None
    assert rewritten("", Rewrite(title="t", content="new")) == "new\n"
