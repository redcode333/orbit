"""Settling a fact the request did not give: what the pages say, and which to believe.

A fact is anything looked up: a price, a version, a date, a rule, a count.

The model reads the pages. Plain code throws out what a page does not show and decides whether the
rest agrees. No site or value is written here: who the official body is, the model has to say.
"""

import re
from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel

from orbit.models import Answer
from orbit.numbers import written
from orbit.search import Page

# Extra searches one job may make before the owner is asked. Each costs one search credit.
LOOK_AGAIN = 2
ASKING = "Which value should I use for "


class Seen(BaseModel):
    value: str
    # The page's own words that show it.
    quote: str
    url: str
    # YYYY-MM-DD as the page gives it, or empty.
    date: str
    # True if the page belongs to the body that sets or publishes this value.
    official: bool


class Value(BaseModel):
    input: str
    # False if only the owner can know it.
    from_the_web: bool
    seen: list[Seen]
    why: str
    # A sharper question to search for, if this does not settle it.
    search: str


class Settling(BaseModel):
    values: list[Value]


def kind_of(type_: str) -> str:
    """How values of an input's type are compared. Empty for lists and objects."""
    name = type_.lower()
    if name.startswith(("number", "int", "float", "decimal")):
        return "number"
    if name.startswith("bool"):
        return "boolean"
    return "text" if name.startswith(("str", "date")) else ""


def typed(value: str, kind: str) -> str | int | float | bool | None:
    """The value as the program takes it, or None if the words do not hold one."""
    text = value.strip()
    if kind == "number":
        numbers = set(written(text))
        if len(numbers) != 1:
            return None
        number = numbers.pop()
        return int(number) if number.is_integer() else number
    if kind == "boolean":
        word = text.lower().rstrip(".")
        return {"yes": True, "true": True, "no": False, "false": False}.get(word)
    return text or None


def words_of(text: str) -> str:
    """Without the page's markup, case and spacing."""
    return " ".join(re.sub(r"[*#_`|\[\]]", " ", text).lower().split())


def _holds(text: str, part: str) -> bool:
    """True if `part` stands on its own in the text, so that 3.1 is not found in 3.14."""
    return bool(part) and bool(re.search(rf"(?<![\w.]){re.escape(part)}(?!\w|\.\w)", text))


def _supports(quote: str, value: str, kind: str) -> bool:
    if kind == "number":
        return typed(value, kind) in written(quote)
    if kind == "boolean":
        # Yes or no is a reading of the words, which the quote lets the owner check.
        return typed(value, kind) is not None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return _holds(words_of(quote), words_of(value))
    # Pages write a date in many ways, but its year and day are in all of them.
    return {day.year, day.day} <= set(written(quote.replace("-", " ")))


def on_the_page(seen: Sequence[Seen], pages: Sequence[Page], kind: str) -> list[Seen]:
    """Only what the page named really shows, so that nothing can be made up."""
    shown: dict[str, str] = {}
    for page in pages:
        shown[page.url] = f"{shown.get(page.url, '')} {words_of(f'{page.title} {page.content}')}"
    return [
        s
        for s in seen
        if words_of(s.quote)
        and words_of(s.quote) in shown.get(s.url, "")
        and _supports(s.quote, s.value, kind)
    ]


def _same(seen: Seen, kind: str) -> object:
    return words_of(seen.value) if kind == "text" else typed(seen.value, kind)


def _day(seen: Seen, today: date) -> date | None:
    try:
        found = date.fromisoformat(seen.date)
    except ValueError:
        return None
    # A date ahead of us is a coming event, not when the value was read.
    return found if found <= today else None


def decide_value(seen: Sequence[Seen], today: date, kind: str) -> Seen | None:
    """The one to use, or None if the pages do not settle it."""
    if not seen:
        return None
    newest = sorted(seen, key=lambda s: (s.official, _day(s, today) or date.min), reverse=True)
    if len({_same(s, kind) for s in seen}) == 1:
        return newest[0]
    official = [s for s in newest if s.official]
    if not official:
        return None
    pick = official[0]
    if len({_same(s, kind) for s in official}) > 1:
        days = [_day(s, today) for s in official]
        latest = _day(pick, today)
        if None in days or len({_same(s, kind) for s in official if _day(s, today) == latest}) > 1:
            return None
    since = _day(pick, today)
    later = [s for s in seen if _same(s, kind) != _same(pick, kind) and not s.official]
    # A newer page that differs may mean the official one is out of date.
    if since and any((_day(s, today) or date.min) > since for s in later):
        return None
    return pick


def sourced(name: str, pick: Seen, seen: Sequence[Seen], why: str, kind: str) -> str:
    """What the owner is told about a value that was settled."""
    if len({_same(s, kind) for s in seen}) == 1:
        rule = "every page that gives it agrees"
    else:
        rule = "the official body's own page, and nothing newer disagrees"
    day = f"dated {pick.date}" if pick.date else "no date shown"
    return f"{name} = {pick.value}, from {pick.url} ({day}). Why: {rule}. {why}".strip()


def question(name: str, meaning: str, seen: Sequence[Seen]) -> str:
    lines = [f"{ASKING}{name}?", meaning]
    if seen:
        lines.append("I could not settle it. What I found:")
        lines += [
            f"- {s.value} from {s.url} ({s.date or 'no date'}{', official' if s.official else ''})"
            for s in _once(seen)
        ]
    else:
        lines.append("I found no page that gives it.")
    return "\n".join(lines)


def _once(seen: Sequence[Seen]) -> list[Seen]:
    return list({(s.value, s.url): s for s in seen}.values())[:8]


def told(answers: Sequence[Answer]) -> dict[str, str]:
    """What the owner said for each value asked about, as typed."""
    return {
        a.question.removeprefix(ASKING).partition("?")[0]: a.answer.strip().removeprefix("use ")
        for a in answers
        if a.question.startswith(ASKING)
    }
