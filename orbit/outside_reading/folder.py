"""Reads many files at once inside a sealed copy: `look` says what is there, `work` does the sum.

The files arrive as one archive under names Orbit chose. What leaves is column names, a few sample
rows, numbers and short cleaned text: never a file.
"""

import datetime
import hashlib
import io
import json
import math
import re
import zipfile
from collections.abc import Sequence
from typing import Any

from clean import MARK, clean_line, clean_text
from read import load, number_of

SAMPLES = 5
SHAPES = 20
NOTES = 3
NAMED = 30
GROUPS = 36
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def month_of(value: object) -> str:
    """The month a date falls in, as YYYY-MM. Numbers with slashes are day first."""
    if isinstance(value, datetime.date):
        return f"{value.year:04}-{value.month:02}"
    text = str(value or "").strip().lower()
    year = month = 0
    if found := re.match(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?(?!\d)", text):
        year, month = int(found[1]), int(found[2])
    elif found := re.match(r"\d{1,2}[-/.](\d{1,2})[-/.](\d{4})(?!\d)", text):
        year, month = int(found[2]), int(found[1])
    elif found := re.match(r"(?:\d{1,2}[- ])?([a-z]{3})[a-z]*[-, ]+(\d{4})(?!\d)", text):
        year = int(found[2])
        month = MONTHS.index(found[1]) + 1 if found[1] in MONTHS else 0
    return f"{year:04}-{month:02}" if 1900 < year < 2200 and 1 <= month <= 12 else ""


def every() -> list[dict[str, Any]]:
    """Each file opened once: its table or its words, or why it could not be."""
    found: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    with zipfile.ZipFile("files.zip") as archive:
        for entry in json.loads(archive.read("list.json")):
            item: dict[str, Any] = {"name": entry["name"]}
            found.append(item)
            try:
                rows, words = load(io.BytesIO(archive.read(entry["inside"])), entry["kind"])
                if rows is not None and not rows:
                    raise ValueError("empty")
            except Exception as error:
                item["broken"] = type(error).__name__
                continue
            if rows is None:
                item["text"] = words
                content = words
            else:
                item["columns"] = [clean_line(str(v or ""), 60) for v in list(rows[0])[:40]]
                item["rows"] = [
                    list(row) for row in rows[1:] if any(v not in (None, "") for v in row)
                ]
                content = json.dumps([item["columns"], item["rows"]], default=str)
            mark = hashlib.sha256(content.encode("utf-8", "replace")).hexdigest()
            if mark in seen:
                item["same_as"] = seen[mark]
            seen.setdefault(mark, entry["name"])
    return found


def _cells(row: Sequence[object]) -> list[str]:
    return ["" if v is None else clean_line(str(v), 60) for v in row[:40]]


def look() -> dict[str, Any]:
    files = every()
    shapes: dict[str, dict[str, Any]] = {}
    samples: list[dict[str, Any]] = []
    for item in files:
        if "columns" not in item or "same_as" in item:
            continue
        key = json.dumps(item["columns"])
        first = key not in shapes
        shape = shapes.setdefault(key, {"columns": item["columns"], "files": 0, "such_as": []})
        shape["files"] += 1
        if len(shape["such_as"]) < 3:
            shape["such_as"].append(item["name"])
        if first and len(samples) < SAMPLES and item["rows"]:
            samples.append({"file": item["name"], "row": _cells(item["rows"][0])})
    for item in files:
        for row in item.get("rows", [])[1:]:
            if len(samples) >= SAMPLES:
                break
            samples.append({"file": item["name"], "row": _cells(row)})
    notes = [
        {"file": item["name"], "text": clean_text(item["text"], 600)}
        for item in files
        if "text" in item
    ]
    return {
        "files": len(files),
        "shapes": list(shapes.values())[:SHAPES],
        "samples": samples,
        "documents": notes[:NOTES],
    }


def _column(columns: Sequence[str], wanted: Sequence[str]) -> int:
    names = [c.casefold() for c in columns]
    for want in wanted:
        if want.casefold() in names:
            return names.index(want.casefold())
    return -1


def work(plan: dict[str, Any]) -> dict[str, Any]:
    """Group the rows, add each group up, then take what was asked across the groups."""
    groups: dict[str, list[float]] = {}
    used: list[str] = []
    skipped: list[list[str]] = []
    rows_used = unread = 0
    per = plan["per"]
    for item in every():
        name = item["name"]
        if "broken" in item:
            skipped.append([name, "could not be opened"])
            continue
        if "same_as" in item:
            skipped.append([name, f"same contents as {item['same_as']}"])
            continue
        if "columns" not in item:
            skipped.append([name, "not a table"])
            continue
        value = _column(item["columns"], plan["value_columns"])
        dated = _column(item["columns"], plan["date_columns"])
        if value < 0:
            skipped.append([name, "no such column"])
            continue
        if (per == "month" or plan["months"]) and dated < 0:
            skipped.append([name, "no date column"])
            continue
        took = 0
        for place, row in enumerate(item["rows"]):
            number = number_of(row[value]) if value < len(row) else None
            if number is None:
                continue
            month = month_of(row[dated]) if 0 <= dated < len(row) else ""
            if (per == "month" or plan["months"]) and not month:
                unread += 1
                continue
            if plan["months"] and month not in plan["months"]:
                continue
            # Files that differ only by numbers, such as sales-north-02 and -03, are one name.
            kind = " ".join(re.findall(r"[^\W\d_]+", name.rsplit(".", 1)[0])).lower() or name
            keys = {"month": month, "file": name, "name": kind, "all": "all"}
            group = keys.get(per, f"{name}:{place}")
            groups.setdefault(group, []).append(number)
            took += 1
        rows_used += took
        if took:
            used.append(name)
        else:
            skipped.append([name, "no rows that fit"])
    totals = {label: math.fsum(found) for label, found in sorted(groups.items())}
    values = list(totals.values())
    result = None
    if values:
        result = {
            "total": math.fsum(values),
            "average": math.fsum(values) / len(values),
            "least": min(values),
            "most": max(values),
            "count": float(rows_used),
        }[plan["operation"]]
    missing: list[str] = []
    if per == "month" and totals:
        first, last = min(totals), max(totals)
        year, month = int(first[:4]), int(first[5:])
        while (label := f"{year:04}-{month:02}") <= last:
            wanted = not plan["months"] or label in plan["months"]
            if label not in totals and wanted:
                missing.append(label)
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        missing += [m for m in plan["months"] if m not in totals and not first <= m <= last]
    shown = (
        list(totals.items()) if per in ("month", "file", "name") and len(totals) <= GROUPS else []
    )
    return {
        "result": None if result is None else round(result, 2),
        "groups": [[label, round(total, 2)] for label, total in shown],
        "group_count": len(totals),
        "used": len(used),
        "rows": rows_used,
        "skipped": skipped[:NAMED],
        "skipped_count": len(skipped),
        "missing": missing[:NAMED],
        "unread_dates": unread,
    }


def main() -> None:
    with open("asked.json", encoding="utf-8") as file:
        asked = json.load(file)
    print(MARK + json.dumps(look() if asked["do"] == "look" else work(asked["plan"])))


if __name__ == "__main__":
    main()
