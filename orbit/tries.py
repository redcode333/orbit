"""Jobs with several good answers: each Builder makes one, plain code drops the broken ones, and
the owner picks.

A try is words, or a page to look at. A page is shown with nothing allowed to run in it, and one
that asks for something to run or be fetched is dropped here first.
"""

import re
from html.parser import HTMLParser
from typing import Literal

from pydantic import BaseModel

from orbit.numbers import written

# How many the owner is offered. A visitor gets one.
TRIES = 3
PICK = "Which one do you want? Press Keep under it, or type what to change."
# Attributes that say where to fetch or go.
LEADS = ("src", "href", "action", "srcset", "data")
LONGEST = {"words": 4000, "page": 30_000}
# Elements that run, load, send or lead somewhere else.
NOT_IN_A_PAGE = frozenset(
    {"script", "iframe", "object", "embed", "form", "link", "meta", "base", "frame", "portal"}
)
FETCHES = re.compile(r"(?i)https?:|javascript:|@import|url\(\s*['\"]?(?!data:|#)")

# An inline drawing names its language by an address that is never fetched.
NAMESPACE = re.compile(r"""\sxmlns(:\w+)?\s*=\s*("[^"]*"|'[^']*')""")


class Draft(BaseModel):
    """What a Builder is asked for."""

    title: str
    body: str


class Tried(BaseModel):
    name: str
    title: str
    body: str
    kind: Literal["words", "page"]
    # "without" or "with" while a skill is being tried.
    trial: str = ""


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.words = 0
        self.fault = ""
        self._unseen = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in NOT_IN_A_PAGE:
            self.fault = f"it has a <{tag}> in it"
        for name, value in attrs:
            if name.startswith("on"):
                self.fault = "it asks for something to run"
            elif name in LEADS and value and not value.startswith(("data:", "#")):
                self.fault = "it points outside the page"
        self._unseen += tag in ("style", "title")

    def handle_endtag(self, tag: str) -> None:
        self._unseen -= tag in ("style", "title") and self._unseen > 0

    def handle_data(self, data: str) -> None:
        if not self._unseen:
            self.words += len(data.split())


def broken(kind: str, body: str, request: str) -> str:
    """Why a try cannot be offered. Empty if it can."""
    if not body.strip():
        return "it is empty"
    if len(body) > LONGEST[kind]:
        return "it is too long"
    if kind == "page":
        page = _Page()
        page.feed(body)
        page.close()
        if page.fault:
            return page.fault
        if FETCHES.search(NAMESPACE.sub("", body)):
            return "it asks for something from outside the page"
        return "" if page.words else "there is nothing to read on it"
    # Wording must not bring figures of its own, such as a price or a date nobody gave.
    known = set(written(request))
    made_up = [f"{n:g}" for n in dict.fromkeys(written(body)) if n not in known and n not in (0, 1)]
    return f"it made up figures ({', '.join(made_up[:4])})" if made_up else ""
