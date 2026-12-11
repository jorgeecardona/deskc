"""A CSV or TSV file of the repository as a page: the table a person can sort and filter.

Nothing is changed or guessed about the text. A cell shows as written. The file is read
leniently: a repeated or empty column name is renamed, a long row adds columns, a bad quote ends
the table with a note. The page never fails on a file.
"""

from __future__ import annotations

import codecs
import csv
import html
import io
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SHEETS = (".csv", ".tsv")
MAX_ROWS = 2000  # rows drawn
MAX_CELLS = 100_000  # cells drawn, so a wide file draws fewer rows
MAX_COLUMNS = 200
MAX_COUNTED = 200_000  # rows counted; more is "more than"
MAX_CELL = 2000  # characters of one cell
MAX_SOURCE = 200_000  # characters the agent reads
DELIMITERS = ",;\t|"
PLAIN = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
GROUPED = re.compile(r"^-?[$€£]?\d{1,3}(?:,\d{3})+(?:\.\d+)?%?$|^-?[$€£]?\d+(?:\.\d+)?%?$")
SAFE_INTEGER = 2**53


@dataclass(frozen=True)
class Sheet:
    """The part of a file that is drawn. ``rows`` count is ``total`` (None when it passed the limit)."""

    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    total: int
    counted_all: bool
    problem: str = ""
    numbers: tuple[int, ...] = ()  # the number of each drawn row in its file, when not 1, 2, 3...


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


def number(text: str) -> float | None:
    """The value of a cell that is a number as written: ``12``, ``1,234.5``, ``12%``, ``$9``."""
    cell = text.strip()
    if not cell or not (PLAIN.match(cell) or GROUPED.match(cell)):
        return None
    if re.match(r"^-?[$€£]?0\d", cell):
        return None  # an id such as 007 is text
    value = float(re.sub(r"[,$€£%]", "", cell))
    return value if abs(value) < SAFE_INTEGER else None


def _head(sheet: Sheet, numeric: list[bool]) -> str:
    cells = ['<th scope="col" tabindex="0" data-type="number" class="num">#</th>']
    for name, is_number in zip(sheet.columns, numeric, strict=True):
        kind = 'data-type="number" class="num"' if is_number else 'data-type="text"'
        cells.append(f'<th scope="col" tabindex="0" {kind}>{html.escape(name)}</th>')
    return f"<thead><tr>{''.join(cells)}</tr></thead>"


def _body(sheet: Sheet, numeric: list[bool]) -> str:
    out: list[str] = []
    for index, row in enumerate(sheet.rows):
        line = sheet.numbers[index] if sheet.numbers else index + 1
        cells = [f'<td class="num" data-v="{line}">{line}</td>']
        for column in range(len(sheet.columns)):
            text = row[column] if column < len(row) else ""
            value = number(text) if numeric[column] else None
            data = f' class="num" data-v="{value!r}"' if value is not None else ""
            cells.append(f'<td{data} title="{html.escape(text)}">{html.escape(text)}</td>')
        out.append(f"<tr>{''.join(cells)}</tr>")
    return f"<tbody>{''.join(out)}</tbody>"


def _numeric(sheet: Sheet) -> list[bool]:
    """Which columns sort as numbers: every cell that is not empty is a number as written."""
    out: list[bool] = []
    for index in range(len(sheet.columns)):
        cells = [r[index] for r in sheet.rows if index < len(r) and r[index].strip()]
        out.append(bool(cells) and all(number(c) is not None for c in cells))
    return out


def _count(n: int, *, all_counted: bool) -> str:
    return f"{n:,}" if all_counted else f"more than {n:,}"


def table_block(sheet: Sheet) -> str:
    """One line of counts and the table of a sheet, or a note when it has no columns."""
    if not sheet.columns:
        return '<p class="deskc-table-note">The file is empty.</p>'
    drawn = len(sheet.rows)
    rows = "row" if sheet.total == 1 and sheet.counted_all else "rows"
    columns = "column" if len(sheet.columns) == 1 else "columns"
    line = f"{_count(sheet.total, all_counted=sheet.counted_all)} {rows}, {len(sheet.columns)} {columns}."
    if drawn < sheet.total:
        line += f" The first {drawn:,} rows are shown. Sort and filter use these rows only."
    if sheet.problem:
        line += f" {sheet.problem}"
    numeric = _numeric(sheet)
    return (
        f'<p class="deskc-table-note">{html.escape(line)}</p>'
        '<div class="deskc-table sheet"><input type="search" placeholder="Filter rows" '
        'aria-label="Filter rows"><span class="deskc-count" aria-live="polite"></span>'
        f'<div class="deskc-table-scroll"><table>{_head(sheet, numeric)}{_body(sheet, numeric)}'
        "</table></div></div>"
    )


def sheet_html(text: str, name: str, suffix: str) -> str:
    """The page body for a table file: a title, one line of counts, and the table."""
    return f"<h1>{html.escape(name)}</h1>{table_block(read_sheet(text, suffix))}"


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
