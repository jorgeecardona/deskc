"""A CSV or TSV file of the repository as a page: the table a person can sort and filter.

Nothing is changed or guessed about the text. A cell shows as written. The file is read
leniently: a repeated or empty column name is renamed, a long row adds columns, a bad quote ends
the table with a note. The page never fails on a file.
"""

from __future__ import annotations

import codecs
import csv
import io
from functools import lru_cache
from pathlib import Path

from deskc.grid import MAX_CELL, Panel, Sheet, grid, grid_page, number

SHEETS = (".csv", ".tsv")
MAX_ROWS = 2000  # rows drawn
MAX_CELLS = 100_000  # cells drawn, so a wide file draws fewer rows
MAX_COLUMNS = 200
MAX_COUNTED = 200_000  # rows counted; more is "more than"
MAX_SOURCE = 200_000  # characters the agent reads
DELIMITERS = ",;\t|"


def decode(raw: bytes) -> str:
    """The text of a file in the encoding Excel or a script most likely wrote it in."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def delimiter(text: str, suffix: str) -> str:
    """The cell separator: a tab for ``.tsv``, else the most frequent of ``, ; tab |`` in line 1."""
    if suffix == ".tsv":
        return "\t"
    first = next((line for line in text.splitlines() if line.strip()), "")
    counts = dict.fromkeys(DELIMITERS, 0)
    quoted = False
    for char in first:
        if char == '"':
            quoted = not quoted
        elif not quoted and char in counts:
            counts[char] += 1
    best = max(counts, key=lambda c: (counts[c], c == ","))
    return best if counts[best] else ","


def names(header: list[str]) -> list[str]:
    """Column names that are filled in and different: ``col 2``, ``name 2``."""
    out: list[str] = []
    for index, raw in enumerate(header, 1):
        name = raw.strip() or f"col {index}"
        base, number = name, 1
        while name in out:
            number += 1
            name = f"{base} {number}"
        out.append(name)
    return out


def cut(text: str) -> str:
    return text if len(text) <= MAX_CELL else text[:MAX_CELL] + "…"


def read_sheet(text: str, suffix: str) -> Sheet:
    """The header and the first rows of ``text``, and how many rows the file has."""
    reader = csv.reader(
        io.StringIO(text.removeprefix("﻿"), newline=""), delimiter=delimiter(text, suffix)
    )
    columns: list[str] = []
    rows: list[tuple[str, ...]] = []
    total = 0
    problem = ""
    try:
        for row in reader:
            if not any(c.strip() for c in row):
                continue
            if not columns:
                columns = names(row[:MAX_COLUMNS])
                if len(row) > MAX_COLUMNS:
                    problem = f"Only the first {MAX_COLUMNS} columns are shown."
                continue
            total += 1
            if total > MAX_COUNTED:
                total = MAX_COUNTED
                return Sheet(tuple(columns), tuple(rows), total, counted_all=False, problem=problem)
            if len(rows) >= max(1, min(MAX_ROWS, MAX_CELLS // max(1, len(columns)))):
                continue
            if len(row) > len(columns) and len(columns) < MAX_COLUMNS:
                more = min(len(row), MAX_COLUMNS) - len(columns)
                columns = names([*columns, *[""] * more])
            rows.append(tuple(cut(c) for c in row[: len(columns)]))
    except csv.Error as error:
        problem = f"The file stops being readable at line {reader.line_num}: {error}."
    return Sheet(tuple(columns), tuple(rows), total, counted_all=True, problem=problem)


def sheet_html(text: str, name: str, suffix: str) -> str:
    """The page body for a table file: the grid of its first rows."""
    sheet = read_sheet(text, suffix)
    return grid_page(name, [Panel(name, grid(sheet))])


@lru_cache(maxsize=8)
def _cached(path: str, mtime: int, size: int) -> str:
    del mtime, size
    file = Path(path)
    return sheet_html(decode(file.read_bytes()), file.name, file.suffix)


def sheet_page(path: Path) -> str:
    """The page body of a CSV or TSV file. It is parsed again only when the file changes."""
    stat = path.stat()
    return _cached(str(path), stat.st_mtime_ns, stat.st_size)


def sheet_source(path: Path) -> str:
    """The text of the file for the agent, cut at 200,000 characters."""
    text = decode(path.read_bytes())
    if len(text) <= MAX_SOURCE:
        return text
    return f"{text[:MAX_SOURCE]}\n… (cut: the file has {path.stat().st_size:,} bytes)"


__all__ = ["number", "read_sheet", "sheet_html", "sheet_page", "sheet_source"]
