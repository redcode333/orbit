"""Outside reading: anything that did not come from the owner is opened only in a sealed copy.

Only what the plain code there has cleaned comes back, and it is checked again out here.
"""

import io
import json
import zipfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ValidationError

from orbit.data import as_data
from orbit.interfaces import SealedCopy
from orbit.outside_reading.clean import MARK, clean_line, clean_text
from orbit.search import KEPT, Page

HERE = Path(__file__).parent
SECONDS = 60
READERS = "/opt/readers/bin/python"
KINDS = {".xlsx": "xlsx", ".csv": "csv", ".pdf": "pdf", ".txt": "txt"}


class OutsideError(Exception):
    pass


class Numbers(BaseModel):
    column: str
    count: int
    sum: float
    least: float
    most: float


class Contents(BaseModel):
    """What was in a file. `broken` says why it could not be read."""

    name: str
    columns: list[str] = []
    rows: int = 0
    sample: list[list[str]] = []
    numbers: list[Numbers] = []
    text: str = ""
    broken: str = ""

    def for_model(self) -> str:
        return as_data("a file", self.model_dump_json(exclude_defaults=True))


def _source(name: str) -> bytes:
    return (HERE / name).read_bytes()


async def _run(copy: SealedCopy, command: list[str], seconds: float = SECONDS) -> object:
    report = await copy.run(command, seconds)
    if report.flagged or report.stopped is not None or report.exit_code:
        raise OutsideError(report.stopped or "it could not be opened safely")
    for line in reversed(report.stdout.splitlines()):
        if line.startswith(MARK):
            try:
                return json.loads(line.removeprefix(MARK))
            except ValueError:
                break
    raise OutsideError("nothing readable came back")


async def clean_pages(
    copy: SealedCopy, pages: Sequence[Page], most: int = KEPT
) -> tuple[Page, ...]:
    """Web pages with what a reader could not see taken out, cut to size."""
    asked = {"most": most, "pages": [page.model_dump() for page in pages]}
    await copy.put({"clean.py": _source("clean.py"), "outside.json": json.dumps(asked).encode()})
    found = await _run(copy, ["python3", "clean.py"])
    try:
        cleaned = [Page.model_validate(page) for page in found]  # pyright: ignore
    except (TypeError, ValidationError):
        raise OutsideError("nothing readable came back") from None
    # An address is only ever one that the search itself gave.
    given = {page.url for page in pages}
    return tuple(
        Page(
            title=clean_line(page.title, 200),
            url=page.url,
            content=clean_text(page.content, KEPT),
        )
        for page in cleaned
        if page.url in given
        and page.url.startswith(("https://", "http://"))
        and not any(c.isspace() or not c.isprintable() for c in page.url)
    )


async def read_file(copy: SealedCopy, name: str, data: bytes) -> Contents:
    """Read one file. Its name picks the reader and goes no further into the copy."""
    shown = clean_line(PurePosixPath(name.replace("\\", "/")).name, 120)
    kind = KINDS.get(PurePosixPath(shown).suffix.lower())
    if kind is None:
        return Contents(name=shown, broken="not an Excel, CSV, PDF or text file")
    inside = f"file.{kind}"
    await copy.put({"clean.py": _source("clean.py"), "read.py": _source("read.py"), inside: data})
    try:
        found = await _run(copy, [READERS, "read.py", inside, kind])
        if not isinstance(found, dict):
            raise OutsideError("nothing readable came back")
        return Contents.model_validate({**found, "name": shown})  # pyright: ignore
    except (OutsideError, ValidationError) as error:
        return Contents(name=shown, broken=str(error)[:120])


FOLDER_SECONDS = 300
MOST_EACH = 5_000_000
MOST_TOGETHER = 12_000_000


class Shape(BaseModel):
    columns: list[str]
    files: int
    such_as: list[str]


class Look(BaseModel):
    """What the model may see of the files: column names, five rows and a little text."""

    files: int
    shapes: list[Shape]
    samples: list[dict[str, str | list[str]]]
    documents: list[dict[str, str]]


class Worked(BaseModel):
    result: float | None
    groups: list[tuple[str, float]]
    group_count: int
    used: int
    rows: int
    skipped: list[tuple[str, str]]
    skipped_count: int
    missing: list[str]
    unread_dates: int


def pack(files: Sequence[tuple[str, bytes]]) -> tuple[bytes, list[tuple[str, str]]]:
    """One archive under names of our own, and what was left out of it and why."""
    archive = io.BytesIO()
    listed: list[dict[str, str]] = []
    left: list[tuple[str, str]] = []
    total = 0
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as packed:
        for place, (name, data) in enumerate(files):
            shown = clean_line(name, 120)
            kind = KINDS.get(PurePosixPath(shown).suffix.lower())
            if kind is None:
                left.append((shown, "not an Excel, CSV, PDF or text file"))
            elif len(data) > MOST_EACH or total + len(data) > MOST_TOGETHER:
                left.append((shown, "too large"))
            else:
                total += len(data)
                inside = f"f{place:05}.{kind}"
                packed.writestr(inside, data)
                listed.append({"inside": inside, "name": shown, "kind": kind})
        packed.writestr("list.json", json.dumps(listed))
    return archive.getvalue(), left


async def _folder(copy: SealedCopy, asked: dict[str, object]) -> object:
    await copy.put({"asked.json": json.dumps(asked).encode()})
    return await _run(copy, [READERS, "folder.py"], FOLDER_SECONDS)


async def put_folder(copy: SealedCopy, archive: bytes) -> None:
    code = {name: _source(name) for name in ("clean.py", "read.py", "folder.py")}
    await copy.put({**code, "files.zip": archive})


async def look_folder(copy: SealedCopy) -> Look:
    try:
        return Look.model_validate(await _folder(copy, {"do": "look"}))
    except ValidationError:
        raise OutsideError("nothing readable came back") from None


async def work_folder(copy: SealedCopy, plan: dict[str, object]) -> Worked:
    try:
        return Worked.model_validate(await _folder(copy, {"do": "work", "plan": plan}))
    except ValidationError:
        raise OutsideError("nothing readable came back") from None


class Probed(BaseModel):
    """What a PDF could do besides show pages. Counts and site names, never its contents."""

    is_pdf: bool
    locked: bool
    read: bool
    counts: dict[str, int]
    sites: list[str]


async def probe_pdf(copy: SealedCopy, data: bytes) -> Probed:
    code = {name: _source(name) for name in ("clean.py", "probe.py")}
    await copy.put({**code, "file.pdf": data})
    try:
        return Probed.model_validate(await _run(copy, [READERS, "probe.py", "file.pdf"]))
    except ValidationError:
        raise OutsideError("nothing readable came back") from None
