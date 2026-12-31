"""Orbit's own judgement: what a request needs next.

The model chooses the move. Plain code, here and in the coordinator, holds it to its limits and
shows only what can be traced: quotes a page really has, and numbers somebody wrote.
"""

import re
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from orbit.numbers import written
from orbit.search import Page
from orbit.settle import words_of

# Questions one job may put to the owner of Orbit's own accord.
MOST_QUESTIONS = 3
LONGEST_REPLY = 4000
NUMBERING = re.compile(r"(?m)^\s*\d+[.)]\s+")


class Cited(BaseModel):
    # The page's own words.
    quote: str
    url: str


class Move(BaseModel):
    action: Literal[
        "reply",
        "research",
        "build",
        "ask",
        "check",
        "files",
        "note",
        "saved",
        "inspect",
        "tries",
        "skills",
        "pr",
    ]
    why: str
    # research: one search each.
    questions: list[str] = []
    # ask: the one question for the owner.
    question: str = ""
    reply: str = ""
    # What the reply or the question rests on.
    sources: list[Cited] = []
    # False if there is no single right answer.
    one_answer: bool = True
    # build: True if the owner wants the program itself and no result from it.
    program_only: bool = False
    # check: the pasted program's language, and its first and last lines, word for word.
    language: Literal["python", "javascript", "shell"] = "python"
    begins: str = ""
    ends: str = ""
    # note: its title, and the words to keep.
    note_title: str = ""
    note_body: str = ""
    # tries: what each try is, and a clearly different direction for each.
    kind: Literal["words", "page"] = "words"
    ways: list[str] = []
    # tries: the name of a kept skill that fits, or empty.
    skill: str = ""
    # skills: what to search for (empty if the owner wants what suits them), and a small task to
    # try a skill on. kind says whether it makes words or a page.
    query: str = ""
    sample: str = ""
    # pr: the repository exactly as the owner wrote it, the file, and the change.
    repo: str = ""
    path: str = ""
    change: str = ""


def pasted(request: str, begins: str, ends: str) -> str:
    """The program inside a request, cut out of what the owner sent and nothing else."""
    first, last = begins.strip(), ends.strip()
    if not first or not last:
        return ""
    start = request.find(first)
    stop = request.rfind(last)
    return request[start : stop + len(last)] if 0 <= start <= stop else ""


def shown(sources: Sequence[Cited], pages: Sequence[Page]) -> list[Cited]:
    """Only quotes that are word for word on the page they name."""
    text = {p.url: words_of(f"{p.title} {p.content}") for p in pages}
    return [s for s in sources if words_of(s.quote) and words_of(s.quote) in text.get(s.url, "")]


def cited(sources: Sequence[Cited]) -> list[str]:
    return [f'- {s.url}: "{" ".join(s.quote.split())}"' for s in sources]


def unwritten(reply: str, pages: Sequence[Page], said: Sequence[str]) -> list[str]:
    """Numbers in a reply that neither the owner nor any page wrote."""
    known = {n for text in said for n in written(text)}
    known |= {n for p in pages for n in written(f"{p.title} {p.content}")}
    found = written(NUMBERING.sub("", reply))
    return [f"{n:g}" for n in dict.fromkeys(found) if n not in known and n not in (0, 1)]


def composed(move: Move, pages: Sequence[Page], searched: bool, said: Sequence[str]) -> str:
    """The reply as the owner reads it. `said` is what the owner wrote."""
    reply = move.reply.strip()[:LONGEST_REPLY]
    lines = [] if move.one_answer else ["There is no single right answer, so compare:"]
    lines.append(reply)
    sources = shown(move.sources, pages)
    if sources:
        lines += ["Sources:", *cited(sources)]
    if searched and not pages:
        lines.append("I could not search the web, so this is from memory and is not checked.")
        return "\n".join(lines)
    if searched and not sources:
        lines.append("I could not match this to words on any page I read.")
    if unsure := unwritten(reply, pages, said):
        numbers = ", ".join(unsure)
        lines.append(f"Not checked: {numbers} is not in your request or on any page I read.")
    return "\n".join(lines)
