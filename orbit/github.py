"""GitHub through the connector: find skills, read a file, and open a pull request.

There is nothing here that merges, deletes, or writes to a branch that already exists.
"""

import base64
import difflib
import re
import secrets
from typing import Any, cast
from urllib.parse import quote

import httpx

from orbit.models import Frozen

REPO = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")
# How many search hits are looked into, and how many skills are offered.
LOOKED = 6
OFFERED = 3
LONGEST_FILE = 60_000
# A diff longer than this cannot be read before saying Yes, so it is not offered.
LONGEST_SHOWN = 6000
HEADERS = {"User-Agent": "orbit", "Accept": "application/vnd.github+json"}


class GitHubError(Exception):
    pass


# How many of a skill's own scripts are run to see what they do.
MOST_SCRIPTS = 3


class Skill(Frozen):
    title: str
    repo: str
    path: str
    url: str
    about: str
    stars: int
    licence: str
    text: str
    # What its own scripts did when they were run in a sealed copy.
    checked: str = ""


class Proposal(Frozen):
    """One file changed on a new branch, waiting for the owner's Yes."""

    repo: str
    path: str
    base: str
    title: str
    old: str
    new: str
    # The version of the file this was worked out from. Empty for a new file.
    sha: str = ""

    def diff(self) -> str:
        lines = difflib.unified_diff(
            self.old.splitlines(), self.new.splitlines(), "before", "after", lineterm="", n=2
        )
        return "\n".join(lines)

    def shown(self) -> str:
        return (
            f"Press Yes and I will open a pull request on {self.repo}, changing {self.path} on a "
            f"new branch. I never merge it.\n\n{self.diff()}"
        )


def may_change(repo: str, path: str) -> str:
    """Why this file is off limits. Empty if it is not."""
    if not REPO.fullmatch(repo) or ".." in repo:
        return "that is not a repository name like owner/name"
    parts = path.split("/")
    if not path or path.startswith("/") or "\\" in path or any(p in ("", ".", "..") for p in parts):
        return "that is not a file path inside the repository"
    # A workflow runs with the repository's secrets as soon as it is pushed.
    if parts[0].lower() == ".github":
        return "I do not change anything under .github: files there can run with your secrets"
    return ""


def _licence(about: dict[str, Any]) -> str:
    stated = cast("dict[str, Any]", about.get("license") or {})
    return str(stated.get("spdx_id") or "none stated")


class GitHub:
    def __init__(self, address: str, http: httpx.AsyncClient) -> None:
        self._address = address
        self._http = http

    async def skills(self, query: str) -> list[Skill]:
        """Public skills matching the words, the best-starred first."""
        asked = {"q": f"{query[:200]} filename:SKILL.md", "per_page": "20"}
        found = await self._call("GET", "/search/code", params=asked)
        hits: dict[str, str] = {}
        for item in cast("list[dict[str, Any]]", found.get("items", [])):
            repo, path = str(item["repository"]["full_name"]), str(item["path"])
            if len(hits) < LOOKED and REPO.fullmatch(repo):
                hits.setdefault(repo, path)
        ranked: list[tuple[int, str, str, dict[str, Any]]] = []
        for repo, path in hits.items():
            about = await self._call("GET", f"/repos/{repo}")
            if not about.get("private"):
                ranked.append((int(about.get("stargazers_count") or 0), repo, path, about))
        skills: list[Skill] = []
        for stars, repo, path, about in sorted(ranked, key=lambda r: -r[0]):
            if len(skills) == OFFERED:
                break
            try:
                # A long skill is read from the start, as far as is used.
                text, _ = await self.file(repo, path, cut=True)
            except GitHubError:
                continue
            if not text.strip():
                continue
            folder = path.rsplit("/", 1)[0] if "/" in path else repo.split("/")[1]
            skills.append(
                Skill(
                    title=folder.rsplit("/", 1)[-1][:60],
                    repo=repo,
                    path=path,
                    url=f"https://github.com/{repo}/blob/HEAD/{quote(path)}",
                    about=str(about.get("description") or "")[:300],
                    stars=stars,
                    licence=_licence(about),
                    text=text,
                )
            )
        return skills

    async def scripts(self, repo: str, path: str) -> tuple[list[tuple[str, str]], int]:
        """The small programs that come with a skill, and how many there are in all."""
        folder = f"{path.rsplit('/', 1)[0]}/" if "/" in path else ""
        found: list[str] = []
        for place in (folder.rstrip("/"), f"{folder}scripts"):
            if not place:
                continue
            try:
                listed: object = await self._call("GET", f"/repos/{repo}/contents/{quote(place)}")
            except GitHubError:
                continue
            for entry in cast("list[dict[str, Any]]", listed if isinstance(listed, list) else []):
                name = str(entry.get("path", ""))
                if entry.get("type") == "file" and name.endswith((".py", ".sh", ".js", ".mjs")):
                    found.append(name)
        read: list[tuple[str, str]] = []
        for name in found[:MOST_SCRIPTS]:
            try:
                text, _ = await self.file(repo, name)
            except GitHubError:
                continue
            if text.strip():
                read.append((name.rsplit("/", 1)[-1], text))
        return read, len(found)

    async def file(self, repo: str, path: str, cut: bool = False) -> tuple[str, str]:
        """A text file and its version. Both empty if there is no such file."""
        try:
            found = await self._call("GET", f"/repos/{repo}/contents/{quote(path)}")
        except GitHubError as error:
            if "404" in str(error):
                return "", ""
            raise
        try:
            data = base64.b64decode(found["content"])
            if len(data) > LONGEST_FILE:
                if not cut:
                    raise GitHubError(f"{path} is too large for me to change safely")
                data = data[:LONGEST_FILE]
            return data.decode("utf-8", "replace" if cut else "strict"), str(found["sha"])
        except (KeyError, TypeError, ValueError):
            raise GitHubError(f"{path} is not a text file") from None

    async def default_branch(self, repo: str) -> str:
        return str((await self._call("GET", f"/repos/{repo}"))["default_branch"])

    async def open(self, proposal: Proposal) -> str:
        """A new branch, the one file on it, and a pull request. Returns its address."""
        if why := may_change(proposal.repo, proposal.path):
            raise GitHubError(why)
        repo = f"/repos/{proposal.repo}"
        head = await self._call("GET", f"{repo}/git/ref/heads/{quote(proposal.base)}")
        branch = f"orbit/{secrets.token_hex(4)}"
        ref = {"ref": f"refs/heads/{branch}", "sha": head["object"]["sha"]}
        await self._call("POST", f"{repo}/git/refs", json=ref)
        body = {
            "message": proposal.title,
            "content": base64.b64encode(proposal.new.encode()).decode(),
            "branch": branch,
        }
        if proposal.sha:
            body["sha"] = proposal.sha
        await self._call("PUT", f"{repo}/contents/{quote(proposal.path)}", json=body)
        asked = {"title": proposal.title, "head": branch, "base": proposal.base}
        made = await self._call("POST", f"{repo}/pulls", json=asked)
        return str(made["html_url"])

    async def _call(self, method: str, path: str, **more: Any) -> dict[str, Any]:
        try:
            response = await self._http.request(
                method, self._address + path, headers=HEADERS, timeout=30, **more
            )
        except httpx.HTTPError as error:
            raise GitHubError(f"could not reach GitHub: {type(error).__name__}") from None
        if response.status_code not in (200, 201):
            raise GitHubError(f"GitHub said {response.status_code}")
        try:
            return cast("dict[str, Any]", response.json())
        except ValueError:
            raise GitHubError("GitHub gave no readable answer") from None
