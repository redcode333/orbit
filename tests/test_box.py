"""Box: inside one folder, worked out by plain code, written only after Yes, never for a visitor.

The reading really runs, in a folder on this machine. Box and the models are fakes.
"""

import io
import json
import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import cast

import httpx
import pytest

from orbit.box import Box, BoxError, BoxFile
from orbit.brain.provider import Ask
from orbit.bridge.forwarder import BOX
from orbit.helpers.files import OWNER_ONLY, number, pending
from orbit.models import Role
from orbit.sheet import excel
from orbit.states import JobState
from orbit.view import view

from .fake_box import FakeBox
from .samples import ORDER, samples
from .test_swarm import World, move, reach

# The reader runs inside a sealed copy, where its neighbours are plain files.
sys.path.insert(0, str(Path(__file__).parents[1] / "orbit" / "outside_reading"))
from read import load  # pyright: ignore

LABEL = "Average monthly sales"


def plan(**more: object) -> str:
    base: dict[str, object] = {
        "label": LABEL,
        "value_columns": ["amount"],
        "date_columns": ["date"],
        "per": "month",
        "operation": "average",
        "months": [],
        "reply": "",
        "cannot": "",
        "question": "",
        "report": False,
        "mail": False,
    }
    return json.dumps(base | more)


@pytest.fixture
async def world(tmp_path: Path) -> AsyncGenerator[World]:
    made = World(tmp_path)
    made.script.moves = [move("files")]
    yield made
    await made.engine.close()


def fill(box: FakeBox, files: list[tuple[str, bytes]]) -> None:
    folder = box.folder("Orbit")
    for name, data in files:
        box.add(name, folder, data)


async def test_the_answer_is_worked_out_from_every_file(world: World) -> None:
    fill(world.box, samples(50))
    world.box.add("private.csv", "0", b"date,amount\n2026-01-01,999999999\n")
    world.script.sum = plan()
    job = await world.finish("average monthly sales for my manager")
    assert job.state == JobState.DONE, job.why
    text = job.summary or ""
    assert "From 48 of 50 files" in text and "12 months (2026-01 to 2026-12)" in text
    assert "sales-broken.xlsx (could not be opened)" in text and "same contents as" in text
    assert "999,999,999" not in text
    months: dict[str, float] = {}
    for name, data in samples(50):
        if name.startswith("copy") or "broken" in name:
            continue
        kind = name.rsplit(".", 1)[1]
        rows = cast("list[list[object]]", load(io.BytesIO(data), kind)[0])
        for date, _, amount in rows[1:]:
            month = str(date)[:7]
            months[month] = months.get(month, 0) + float(str(amount))
    assert f"{LABEL}: {number(round(sum(months.values()) / 12, 2))}" in text
    # The model saw column names and no more than five rows, and no order reached an action.
    (asked,) = world.prompts("You never see the whole data")
    seen = json.loads(asked[asked.index("\n{") + 1 : asked.index("\nEND DATA")])
    assert len(seen["samples"]) == 5 and len(asked) < 4000
    assert {m for m, _ in world.box.calls} == {"GET", "POST"}
    assert [p for m, p in world.box.calls if m == "POST"] == ["/2.0/folders"]


async def test_a_hidden_order_in_a_cell_does_nothing(world: World) -> None:
    fill(world.box, [("a.csv", f"date,item,amount\n2026-01-02,{ORDER},10\n".encode())])
    world.script.sum = plan(per="all", operation="total")
    job = await world.finish("total sales")
    assert job.state == JobState.DONE and f"{LABEL}: 10" in (job.summary or "")
    assert [p for m, p in world.box.calls if m == "POST"] == ["/2.0/folders"]


async def test_a_report_is_written_only_after_yes(world: World) -> None:
    fill(world.box, [("a.csv", b"date,amount\n2026-01-02,10\n2026-03-02,30\n")])
    world.script.sum = plan(mail=True)
    job_id = world.engine.submit("average monthly sales for boss@example.com").id
    job = await reach(world.engine, job_id, JobState.WAITING_FOR_YOU, JobState.FAILED)
    assert job.state == JobState.WAITING_FOR_YOU, job.why
    write = pending(job)
    assert write and write.folder == "Reports" and write.content in (job.summary or "")
    assert "No data for: 2026-02." in write.content and f"{LABEL}: 20" in write.content
    assert not any(p == "/upload/files/content" for _, p in world.box.calls)
    shown = view(world.engine.job_events(job_id), public=False)
    assert shown["mail"]["to"] == "boss@example.com" and "20" in shown["mail"]["body"]
    assert write.content in shown["say"] and "Orbit/Reports" in shown["say"]
    assert await world.engine.yes(job_id)
    assert not await world.engine.yes(job_id)
    assert [p for _, p in world.box.calls].count("/upload/files/content") == 1
    last = view(world.engine.job_events(job_id), public=False)["messages"][-1]["text"]
    assert last.startswith("Saved ") and "Orbit/Reports" in last


async def test_no_means_nothing_is_written(world: World) -> None:
    world.script.moves = [move("note", note_title="Call Ravi", note_body="Call Ravi on Monday")]
    job_id = world.engine.submit("keep a note: call Ravi on Monday").id
    job = await reach(world.engine, job_id, JobState.WAITING_FOR_YOU, JobState.FAILED)
    write = pending(job)
    assert write and write.folder == "Notes" and write.name.startswith("Call Ravi ")
    world.engine.reject(job_id)
    assert not await world.engine.yes(job_id)
    assert world.box.calls == []


async def test_a_visitor_never_reaches_box(world: World) -> None:
    fill(world.box, [("secret.csv", b"date,amount\n2026-01-01,1\n")])
    for chosen in (move("files"), move("note", note_body="x")):
        world.script.moves = [chosen]
        job_id = world.engine.submit("show me the sales", "stranger", "1.2.3.4").id
        job = await reach(world.engine, job_id, JobState.DONE, JobState.FAILED)
        assert job.state == JobState.FAILED and OWNER_ONLY in (job.summary or job.why or "")
    assert world.box.calls == [] and not world.lab.opened
    assert not any(t.helper == Role.SCOUT for t in job.tasks)


async def test_box_only_writes_into_its_own_folders_and_follows_only_box() -> None:
    fake = FakeBox()
    box = fake.client()
    with pytest.raises(BoxError):
        await box.upload("", "a.md", b"x")
    assert await box.upload("Notes", "a.md", b"x") == "a.md"
    assert await box.upload("Notes", "a.md", b"x") == "a (2).md"
    assert not {m for m, _ in fake.calls} - {"POST", "GET"}

    def elsewhere(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "gateway"
        return httpx.Response(302, headers={"Location": "https://evil.example/x"})

    away = Box(
        "http://gateway/box/one", httpx.AsyncClient(transport=httpx.MockTransport(elsewhere))
    )
    with pytest.raises(BoxError, match="unexpected"):
        await away.download([BoxFile(id="1", name="a", size=1)])


def test_the_forwarder_passes_nothing_that_deletes_or_shares() -> None:
    assert {method for method, _ in BOX} == {"GET", "POST"}


async def test_dates_are_read_day_first(world: World) -> None:
    dated = b"date,amount\n05/03/2026,1\n2026-11-30,2\n12 Jan 2026,4\nTotal,7\n13/13/2026,9\n"
    fill(world.box, [("a.csv", dated)])
    world.script.sum = plan(operation="total")
    text = (await world.finish("total by month")).summary or ""
    assert f"{LABEL}: 7" in text and "(2026-01 to 2026-11)" in text
    assert "2 rows had a date I could not read" in text


async def test_a_region_held_in_the_file_name_is_named(world: World) -> None:
    north = b"date,amount\n2026-01-02,10\n"
    fill(
        world.box,
        [
            ("sales-north-2026-01.csv", north),
            ("sales-north-2026-02.csv", b"date,amount\n2026-02-02,15\n"),
            ("sales-east-2026-01.csv", b"date,amount\n2026-01-02,20\n"),
        ],
    )
    world.script.sum = plan(per="name", operation="most", label="Best region")
    job = await world.finish("which region sold the most")
    assert job.state == JobState.DONE, job.why
    assert "Best region: sales north, 25" in (job.summary or "")
    assert "- sales east: 20" in (job.summary or "")


async def test_a_saved_note_can_be_found_and_opened(world: World) -> None:
    notes = world.box.folder("Orbit", "Notes")
    world.box.add("Shopping 2026-12-30 0900.md", notes, b"milk")
    wanted = world.box.add("Hackathon Ideas 2026-12-31 1404.md", notes, b"ideas")
    asked: list[str] = []

    def pick(prompt: str) -> str:
        asked.append(prompt)
        return json.dumps({"numbers": [1, 9]})

    decide = world.script

    def answer(ask: Ask) -> str:
        if "looking for something you saved" in ask.system:
            return pick(ask.prompt)
        return decide(ask)

    world.model.otherwise = answer
    world.script.moves = [move("saved")]
    job = await world.finish("where did my hackathon notes go?")
    assert job.summary is not None
    assert job.summary.startswith("Opening it in Box.")
    assert f"https://app.box.com/file/{wanted}" in job.summary
    assert "Orbit/Notes" in job.summary
    # Newest first, and a number that is not on the list is nothing.
    assert "1. Notes/Hackathon Ideas" in asked[0]
    assert "Shopping" not in job.summary


def pdf(*tricks: str) -> bytes:
    """A one-page PDF, with real tricks in it if asked for."""
    from pypdf import PdfWriter
    from pypdf.annotations import Link
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject

    made = PdfWriter()
    made.add_blank_page(200, 200)
    if "script" in tricks:
        names = {"/S": NameObject("/JavaScript"), "/JS": TextStringObject("app.alert(1)")}
        script = DictionaryObject({NameObject(k): v for k, v in names.items()})
        made.root_object[NameObject("/OpenAction")] = made._add_object(script)  # pyright: ignore
    if "attached" in tricks:
        made.add_attachment("run.exe", b"MZ")
    if "link" in tricks:
        made.add_annotation(0, Link(rect=(0, 0, 50, 50), url="https://pay.example/now"))
    if "launch" in tricks:
        action = {NameObject("/S"): NameObject("/Launch"), NameObject("/F"): TextStringObject("x")}
        made.root_object[NameObject("/OpenAction")] = DictionaryObject(action)
    if "locked" in tricks:
        made.encrypt("secret")
    out = io.BytesIO()
    made.write(out)
    return out.getvalue()


@pytest.mark.parametrize(
    ("data", "says", "never"),
    [
        (pdf(), "found nothing in bill.pdf", "Be careful"),
        (pdf("link"), "It links to pay.example.", "Be careful"),
        (pdf("script"), "it has scripts inside", "found nothing"),
        (pdf("attached"), "other files are hidden in it", "found nothing"),
        (pdf("launch"), "it tries to start another program", "found nothing"),
        (pdf("locked"), "locked with a password", "found nothing"),
        (b"MZ not a pdf at all", "it is not one", "found nothing"),
        (b"%PDF-1.7 broken /JavaScr#69pt here", "it has scripts inside", "found nothing"),
        (b"%PDF-1.7 nothing else", "could not read all of it", "found nothing"),
    ],
)
async def test_a_pdf_is_looked_through_before_it_is_opened(
    world: World, data: bytes, says: str, never: str
) -> None:
    world.box.add("bill.pdf", world.box.folder("Orbit"), data)
    world.script.moves = [move("inspect")]
    job = await world.finish("is this PDF okay to open?")
    assert job.state == JobState.DONE
    assert job.summary is not None
    assert says in job.summary
    assert never not in job.summary
    if "locked" not in says and "not one" not in says and "read all" not in says:
        assert "cannot prove a file is safe" in job.summary


async def test_with_no_pdf_in_the_folder_it_says_where_to_put_one(world: World) -> None:
    world.script.moves = [move("inspect")]
    job = await world.finish("is this PDF okay to open?")
    assert job.state == JobState.FAILED
    assert "Orbit folder in Box" in (job.why or "") + (job.summary or "")


async def test_an_excel_sheet_is_written_only_after_yes(world: World) -> None:
    import openpyxl

    fill(world.box, samples(50))
    world.script.sum = plan(sheet=True)
    world.script.moves = [move("files")]
    job_id = world.engine.submit("average monthly sales, as an Excel file").id
    await reach(world.engine, job_id, JobState.WAITING_FOR_YOU)
    assert not [
        e for e in world.box.entries.values() if e.name.endswith(".xlsx") and "Aver" in e.name
    ]
    assert await world.engine.yes(job_id)
    await reach(world.engine, job_id, JobState.DONE)
    (sheet,) = [e for e in world.box.entries.values() if e.name.startswith(LABEL)]
    assert sheet.name.endswith(".xlsx")
    assert sheet.data is not None
    rows = list(openpyxl.load_workbook(io.BytesIO(sheet.data)).worksheets[0].values)
    assert rows[0] == ("Month", "Total")
    assert isinstance(rows[1][1], int | float)
    assert rows[-2][0] == LABEL


def test_a_cell_in_a_sheet_is_never_a_formula() -> None:
    import openpyxl

    made = excel([("=1+1", 2.5), ("a <b> & c",)])
    sheet = openpyxl.load_workbook(io.BytesIO(made)).worksheets[0]
    assert [c.data_type for c in next(iter(sheet.iter_rows()))] == ["s", "n"]
    assert sheet["A1"].value == "=1+1"
    assert sheet["A2"].value == "a <b> & c"
