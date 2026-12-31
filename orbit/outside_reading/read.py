"""Reads one Excel, CSV, PDF or text file inside a sealed copy and says what is in it.

What leaves is column names, numbers, a few sample rows and short cleaned text: never the file.
"""

import csv
import io
import json
import math
import sys
from collections.abc import Iterable, Sequence

from clean import MARK, clean_line, clean_text

SAMPLE_ROWS = 5
MOST_ROWS = 200_000
MOST_COLUMNS = 40
CELL = 80
TEXT = 2000
MOST_PAGES = 100


def number_of(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        number = float(value)
    else:
        try:
            number = float(str(value).replace(",", "").strip())
        except ValueError:
            return None
    return number if math.isfinite(number) else None


def _cell(value: object) -> str:
    return "" if value is None else clean_line(str(value), CELL)


def table(rows: Iterable[Sequence[object]]) -> dict[str, object]:
    """The first row names the columns. Sums are worked out here, by plain code."""
    every = iter(rows)
    first: Sequence[object] = next(every, ())
    columns = [_cell(value) for value in list(first)[:MOST_COLUMNS]]
    sample: list[list[str]] = []
    totals: list[list[float]] = [[] for _ in columns]
    count = 0
    for row in every:
        values = list(row)[: len(columns)]
        if all(value in (None, "") for value in values):
            continue
        count += 1
        if count > MOST_ROWS:
            raise ValueError("too many rows")
        if len(sample) < SAMPLE_ROWS:
            sample.append([_cell(value) for value in values])
        for place, value in enumerate(values):
            if (number := number_of(value)) is not None:
                totals[place].append(number)
    numbers = [
        {
            "column": columns[place],
            "count": len(found),
            "sum": round(math.fsum(found), 6),
            "least": min(found),
            "most": max(found),
        }
        for place, found in enumerate(totals)
        if found
    ]
    return {"columns": columns, "rows": count, "sample": sample, "numbers": numbers}


def load(source: str | io.BytesIO, kind: str) -> tuple[list[Sequence[object]] | None, str]:
    """The rows of a table, or else the words of a document."""
    if kind == "xlsx":
        import openpyxl

        book = openpyxl.load_workbook(source, read_only=True, data_only=True)
        shown = [sheet for sheet in book.worksheets if sheet.sheet_state == "visible"]
        rows: list[Sequence[object]] = []
        for row in shown[0].iter_rows(values_only=True):
            rows.append(row)
            if len(rows) > MOST_ROWS:
                raise ValueError("too many rows")
        book.close()
        return rows, ""
    if kind == "pdf":
        import pypdf

        pages = pypdf.PdfReader(source).pages
        return None, "\n".join(page.extract_text() for page in list(pages)[:MOST_PAGES])
    if isinstance(source, str):
        with open(source, "rb") as file:
            source = io.BytesIO(file.read())
    words = source.getvalue().decode("utf-8-sig", errors="replace")
    if kind == "csv":
        return list(csv.reader(io.StringIO(words))), ""
    return None, words[: TEXT * 20]


def read(path: str, kind: str) -> dict[str, object]:
    rows, words = load(path, kind)
    return {"text": clean_text(words, TEXT)} if rows is None else table(rows)


def main() -> None:
    path, kind = sys.argv[1], sys.argv[2]
    try:
        found = read(path, kind)
    except Exception as error:
        found = {"broken": type(error).__name__}
    print(MARK + json.dumps(found))


if __name__ == "__main__":
    main()
