"""Looks inside a PDF, in a sealed copy, for what it could do besides show pages.

Nothing in it is run or followed. What leaves is counts and the names of sites, never its contents.
"""

import json
import re
import sys
from typing import Any
from urllib.parse import urlsplit

import pypdf
from clean import MARK
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

MOST_OBJECTS = 200_000
DEEPEST = 40
# What an action is called in a PDF, and what we call it.
ACTIONS = {
    "/JavaScript": "scripts",
    "/Launch": "launches",
    "/SubmitForm": "sends",
    "/ImportData": "sends",
    "/GoToR": "other_files",
    "/GoToE": "other_files",
    "/RichMedia": "media",
    "/Movie": "media",
}
KINDS = ["scripts", "launches", "opens", "attached", "sends", "other_files", "media", "forms"]
RAW = {
    "scripts": (b"/JavaScript",),
    "launches": (b"/Launch",),
    "attached": (b"/EmbeddedFile",),
}


class Found:
    def __init__(self) -> None:
        self.counts: dict[str, int] = dict.fromkeys(KINDS, 0)
        self.sites: set[str] = set()

    def action(self, given: Any) -> bool:
        """Whether this is an action that does more than move to a page."""
        found = given.get_object() if isinstance(given, IndirectObject) else given
        if not isinstance(found, DictionaryObject):
            return False
        kind = str(found.get("/S", ""))
        return kind in ACTIONS or kind == "/URI"

    def walk(self, value: Any, depth: int = 0) -> None:
        """Other objects are not followed from here: each is looked at in its own turn."""
        if depth > DEEPEST or isinstance(value, IndirectObject):
            return
        if isinstance(value, ArrayObject):
            for part in value:
                self.walk(part, depth + 1)
            return
        if not isinstance(value, DictionaryObject):
            return
        kind = str(value.get("/S", ""))
        if kind in ACTIONS:
            self.counts[ACTIONS[kind]] += 1
        elif "/JS" in value:
            self.counts["scripts"] += 1
        if "/OpenAction" in value and self.action(value.raw_get("/OpenAction")):
            self.counts["opens"] += 1
        if "/AA" in value:
            self.counts["opens"] += 1
        if str(value.get("/Type", "")) == "/EmbeddedFile" or "/EF" in value:
            self.counts["attached"] += 1
        if "/XFA" in value:
            self.counts["forms"] += 1
        if "/URI" in value:
            self.sites.add((urlsplit(str(value["/URI"])).hostname or "")[:100])
        for key in value:
            self.walk(value.raw_get(key), depth + 1)


def plain(data: bytes) -> bytes:
    """Names can be written as #4a#53 to hide them."""
    return re.sub(rb"#([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), data)


def probe(path: str) -> dict[str, Any]:
    with open(path, "rb") as file:
        data = file.read()
    found = Found()
    said: dict[str, Any] = {"is_pdf": b"%PDF-" in data[:1024], "locked": False, "read": False}
    try:
        reader = pypdf.PdfReader(path, strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            said["locked"] = True
        else:
            found.walk(reader.trailer)
            numbers = {n for table in reader.xref.values() for n in table} | set(reader.xref_objStm)
            for number in sorted(numbers)[:MOST_OBJECTS]:
                generation = next((g for g, table in reader.xref.items() if number in table), 0)
                try:
                    found.walk(reader.get_object(IndirectObject(number, generation, reader)))
                except Exception:  # one broken object must not hide the rest
                    continue
            said["read"] = len(numbers) <= MOST_OBJECTS
    except Exception:
        said["read"] = False
    # Seen in the bytes though not where a reader looks: hidden, or left from an older version.
    bare = plain(data)
    for kind, names in RAW.items():
        if not found.counts[kind] and any(re.search(re.escape(n) + rb"\b", bare) for n in names):
            found.counts[kind] = 1
    return {**said, "counts": found.counts, "sites": sorted(found.sites - {""})[:50]}


if __name__ == "__main__":
    print(MARK + json.dumps(probe(sys.argv[1])))
