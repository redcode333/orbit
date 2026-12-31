"""Cleans text that came from somebody else. It runs inside a sealed copy.

Standard library only: the copy is given this one file and the text, and has no internet.
"""

import json
import re
import unicodedata
from html.parser import HTMLParser

MARK = "@@cleaned@@"
_TAG = re.compile(r"<[A-Za-z/!]")
# Styles that keep words from a reader: not shown, no size, see-through, off the page, or white.
_UNSEEN = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d]*[1-9])"
    r"|opacity\s*:\s*0(?![.\d]*[1-9])|(?:left|top|text-indent)\s*:\s*-\d{3,}"
    r"|(?<![-\w])color\s*:\s*(?:white\b|transparent|#fff(?:fff)?\b"
    r"|rgb\(\s*255\s*,\s*255\s*,\s*255)",
    re.I,
)
_NEVER_SHOWN = {"script", "style", "noscript", "template", "iframe", "object", "svg", "head"}
_NO_END = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}


class _Seen(HTMLParser):
    """Keeps the words a reader of the page would see."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._open: list[tuple[str, bool]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _NO_END:
            return
        values = {name: value or "" for name, value in attrs}
        unseen = (
            tag in _NEVER_SHOWN
            or "hidden" in values
            or values.get("aria-hidden") == "true"
            or bool(_UNSEEN.search(values.get("style", "")))
            or values.get("color", "").lower() in ("white", "#fff", "#ffffff")
        )
        self._open.append((tag, unseen))

    def handle_endtag(self, tag: str) -> None:
        for place in range(len(self._open) - 1, -1, -1):
            if self._open[place][0] == tag:
                del self._open[place:]
                return

    def handle_data(self, data: str) -> None:
        if not any(unseen for _, unseen in self._open):
            self.parts.append(data)


def visible(text: str) -> str:
    """Without invisible characters: zero-width, direction marks, tags and other controls."""
    return "".join(
        char
        for char in text
        if char in "\n\t" or unicodedata.category(char) not in ("Cc", "Cf", "Co", "Cs", "Cn")
    )


def clean_text(text: str, most: int) -> str:
    text = visible(text[: most * 20])
    if _TAG.search(text):
        seen = _Seen()
        seen.feed(text)
        seen.close()
        text = " ".join(seen.parts)
    text = re.sub(r"[^\S\n]+", " ", text)
    return re.sub(r" ?\n[ \n]*", "\n", text).strip()[:most]


def clean_line(text: str, most: int) -> str:
    return " ".join(clean_text(text, most).split())


def main() -> None:
    with open("outside.json", encoding="utf-8") as file:
        asked = json.load(file)
    pages = [
        {
            "title": clean_line(page["title"], 200),
            "url": page["url"],
            "content": clean_text(page["content"], asked["most"]),
        }
        for page in asked["pages"]
    ]
    print(MARK + json.dumps(pages))


if __name__ == "__main__":
    main()
