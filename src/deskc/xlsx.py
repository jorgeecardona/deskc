"""An Excel workbook (``.xlsx``) of the repository as a page: each sheet as a sortable table.

The file comes from a repository that may not be yours, so nothing in it runs and the reader is
careful: no new dependency, a size limit on every part of the zip, no DOCTYPE in any XML part (so
no entity can expand), and no part is opened unless the workbook names it. Formulas are never
calculated: the value Excel saved is shown. The page never fails on a file. A part that cannot
be read becomes a note.
"""

from __future__ import annotations

import html
import io
import math
import posixpath
import re
import zipfile
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from xml.parsers import expat

from deskc.spreadsheet import (
    MAX_CELL,
    MAX_COLUMNS,
    MAX_COUNTED,
    MAX_ROWS,
    MAX_SOURCE,
    Sheet,
    cut,
    names,
    table_block,
)

BOOK = ".xlsx"
MAX_SHEETS = 20
MAX_BOOK_CELLS = 200_000  # cells drawn on one page, all sheets together
MAX_ENTRIES = 2000  # parts in the zip
MAX_PART = 50_000_000  # bytes of one part, once unpacked
MAX_UNPACKED = 100_000_000  # bytes of all the parts a page reads
CHUNK = 65_536
MAX_ROW_NUMBER = 1_048_576
MAX_COLUMN_NUMBER = 16_384
CELL_REF = re.compile(r"^([A-Z]{1,3})(\d{1,7})$")
OLE = bytes.fromhex("d0cf11e0")
ZIP = b"PK\x03\x04"
WORKBOOK = "xl/workbook.xml"
RELATIONS = "xl/_rels/workbook.xml.rels"
EPOCH = datetime(1899, 12, 30)  # noqa: DTZ001 (a spreadsheet date has no zone)
EPOCH_1900_EARLY = datetime(1899, 12, 31)  # noqa: DTZ001 (before Excel's 29 February 1900)
EPOCH_1904 = datetime(1904, 1, 1)  # noqa: DTZ001
FIRST_REAL_DAY = 60
LAST_SERIAL = 2_958_465  # 31 December 9999
SECONDS_A_DAY = 86_400
BUILT_IN = {
    1: "0",
    2: "0.00",
    3: "#,##0",
    4: "#,##0.00",
    9: "0%",
    10: "0.00%",
    14: "yyyy-mm-dd",
    15: "d-mmm-yy",
    16: "d-mmm",
    17: "mmm-yy",
    18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM",
    20: "h:mm",
    21: "h:mm:ss",
    22: "m/d/yy h:mm",
    45: "mm:ss",
    46: "[h]:mm:ss",
    47: "mmss.0",
}


class XlsxError(ValueError):
    """A part of the file cannot be read. The message is shown on the page."""


class _Stop(Exception):  # noqa: N818 (not an error: the reader has what it needs)
    """Raised by a handler to end the part early."""


@dataclass(frozen=True)
class Format:
    """How a cell's number is shown: ``kind`` is general, number, percent or date."""

    kind: str = "general"
    decimals: int = 0
    thousands: bool = False


@dataclass(frozen=True)
class Tab:
    """One sheet of a workbook. ``sheet`` is None when there is nothing to draw, and ``note`` says why."""

    name: str
    state: str = "visible"
    sheet: Sheet | None = None
    note: str = ""


@dataclass(frozen=True)
class Workbook:
    """The sheets of a file in the order of the workbook, and what stopped the rest."""

    tabs: tuple[Tab, ...]
    problem: str = ""


@dataclass
class _Budget:
    """The bytes the reader may still unpack."""

    left: int


@dataclass(frozen=True)
class _Raw:
    """A cell that is a string of the shared table, to be filled in when the table is read."""

    index: int


def classify(code: str) -> Format:
    """How a number format code shows a number: a date, a percent, or a count of decimals."""
    bare = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.|_.|\*.', "", code.split(";", maxsplit=1)[0]).lower()
    if re.search(r"[ymdhs]", bare):
        return Format("date")
    found = re.search(r"\.([0#?]+)", bare)
    digits = bool(re.search(r"[0#?]", bare))
    thousands = bool(re.search(r"[0#?],|,[0#?]", bare))
    decimals = len(found.group(1)) if found else 0
    if "%" in bare:
        return Format("percent", decimals, thousands)
    return Format("number", decimals, thousands) if digits else Format()


def _attr(attrs: dict[str, str], name: str) -> str:
    """An attribute by its name without a namespace: ``id`` finds ``r:id`` too."""
    return attrs.get(name) or next((v for k, v in attrs.items() if k.endswith(f" {name}")), "")


def _chunks(archive: zipfile.ZipFile, name: str, budget: _Budget) -> Iterator[bytes]:
    """The unpacked bytes of one part, counted as they come because the header can lie."""
    try:
        info = archive.getinfo(name)
    except KeyError:
        raise XlsxError(f"the file has no part {name}") from None
    if info.flag_bits & 1:
        raise XlsxError("the file is encrypted")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise XlsxError(f"{name} is packed in a way deskc does not read")
    if info.file_size > MAX_PART:
        raise XlsxError(f"{name} is larger than {MAX_PART // 1_000_000} MB")
    seen = 0
    with archive.open(info) as part:
        while chunk := part.read(CHUNK):
            seen += len(chunk)
            budget.left -= len(chunk)
            if seen > MAX_PART or budget.left < 0:
                raise XlsxError("the file unpacks to more than deskc reads")
            yield chunk


def _ignore(_: object) -> None:
    """A handler for an event the reader does not need."""


def _walk(  # noqa: PLR0913 (the part, its limits and the handlers)
    archive: zipfile.ZipFile,
    name: str,
    budget: _Budget,
    *,
    start: Callable[[str, dict[str, str]], None],
    end: Callable[[str], None] = _ignore,
    text: Callable[[str], None] = _ignore,
) -> None:
    """Stream one XML part through the handlers. A DOCTYPE ends it: no entity is ever defined."""
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True

    def refuse(*_: object) -> None:
        raise XlsxError(f"{name} has a DOCTYPE, which deskc does not read")

    parser.StartDoctypeDeclHandler = refuse

    def opened(tag: str, attrs: dict[str, str]) -> None:
        start(tag.rpartition(" ")[2], attrs)

    def closed(tag: str) -> None:
        end(tag.rpartition(" ")[2])

    parser.StartElementHandler = opened
    parser.EndElementHandler = closed
    parser.CharacterDataHandler = text
    for chunk in _chunks(archive, name, budget):
        parser.Parse(chunk, False)  # noqa: FBT003
    parser.Parse(b"", True)  # noqa: FBT003


def _target(base: str, target: str) -> str:
    """The name of the part a relation points at, from the folder of the part that names it."""
    return posixpath.normpath(target.lstrip("/") if target.startswith("/") else f"{base}/{target}")


@dataclass(frozen=True)
class _Entry:
    name: str
    state: str
    rid: str


def _relations(archive: zipfile.ZipFile, budget: _Budget) -> dict[str, tuple[str, str]]:
    """The parts the workbook names: its id mapped to the kind and the part name."""
    found: dict[str, tuple[str, str]] = {}
    parts = set(archive.namelist())

    def start(tag: str, attrs: dict[str, str]) -> None:
        if tag != "Relationship" or attrs.get("TargetMode") == "External":
            return
        name = _target("xl", attrs.get("Target", ""))
        if name in parts:
            found[attrs.get("Id", "")] = (attrs.get("Type", "").rsplit("/", 1)[-1], name)

    _walk(archive, RELATIONS, budget, start=start)
    return found


def _workbook(archive: zipfile.ZipFile, budget: _Budget) -> tuple[list[_Entry], bool]:
    """The sheets in order, and whether dates count from 1904."""
    entries: list[_Entry] = []
    state = {"date1904": False}

    def start(tag: str, attrs: dict[str, str]) -> None:
        if tag == "workbookPr":
            state["date1904"] = attrs.get("date1904", "0") in ("1", "true")
        elif tag == "sheet":
            entries.append(
                _Entry(attrs.get("name", ""), attrs.get("state", "visible"), _attr(attrs, "id"))
            )

    _walk(archive, WORKBOOK, budget, start=start)
    return entries, bool(state["date1904"])


def _formats(archive: zipfile.ZipFile, budget: _Budget) -> list[Format]:
    """The number format of each cell style, in the order the sheets refer to them."""
    codes: dict[int, str] = {}
    styles: list[int] = []
    inside = {"xfs": False}

    def start(tag: str, attrs: dict[str, str]) -> None:
        if tag == "numFmt" and attrs.get("numFmtId", "").isdigit():
            codes[int(attrs["numFmtId"])] = attrs.get("formatCode", "")
        elif tag == "cellXfs":
            inside["xfs"] = True
        elif tag == "xf" and inside["xfs"]:
            raw = attrs.get("numFmtId", "0")
            styles.append(int(raw) if raw.isdigit() else 0)

    def end(tag: str) -> None:
        if tag == "cellXfs":
            inside["xfs"] = False

    try:
        _walk(archive, "xl/styles.xml", budget, start=start, end=end)
    except XlsxError:
        return []
    return [classify(codes.get(i) or BUILT_IN.get(i, "General")) for i in styles]


def _column(letters: str) -> int:
    number = 0
    for char in letters:
        number = number * 26 + ord(char) - 64
    return number


def _date(value: float, *, epoch1904: bool) -> str | None:
    """A date, a date and time, or a time of day as text. None when the number is no date."""
    if not 0 <= value <= LAST_SERIAL:
        return None
    days = int(value)
    seconds = round((value - days) * SECONDS_A_DAY)
    if seconds == SECONDS_A_DAY:
        days, seconds = days + 1, 0
    clock = f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    if value < 1:
        return clock
    base = EPOCH_1904 if epoch1904 else (EPOCH_1900_EARLY if days < FIRST_REAL_DAY else EPOCH)
    try:
        day = (base + timedelta(days=days)).date().isoformat()
    except OverflowError:
        return None
    return day if not seconds else f"{day} {clock}"


def shown(raw: str, fmt: Format, *, epoch1904: bool) -> str:
    """A saved number as Excel shows it: no float noise, the decimals and the percent of its format."""
    try:
        value = float(raw)
    except ValueError:
        return raw
    if not math.isfinite(value):
        return raw
    if fmt.kind == "date":
        return _date(value, epoch1904=epoch1904) or raw
    if fmt.kind == "percent":
        return f"{value * 100:{',' if fmt.thousands else ''}.{fmt.decimals}f}%"
    if fmt.kind == "number":
        return f"{value:{',' if fmt.thousands else ''}.{fmt.decimals}f}"
    return format(value, ".15g")


@dataclass
class _Cells:
    """What a sheet part gave: the header row, the drawn rows (column number to text), the count."""

    header: dict[int, str | _Raw]
    rows: list[tuple[int, dict[int, str | _Raw]]]
    total: int = 0
    counted_all: bool = True
    problem: str = ""


@dataclass
class _Mark:
    """Where the reader is inside a sheet part."""

    row: int = 0
    next_row: int = 1
    in_is: bool = False
    in_ph: bool = False
    take: str = ""
    skip: bool = False  # the rows to draw are read: the rest are only counted
    seen: bool = False  # a row being skipped has a value


@dataclass
class _Cell:
    """The parts of the cell being read."""

    kind: str = "n"
    style: str = "0"
    column: int = 1
    v: str = ""
    inline: str = ""


def _read_cells(  # noqa: C901, PLR0915 (one handler for each tag of the part)
    archive: zipfile.ZipFile, name: str, budget: _Budget, formats: list[Format], *, epoch1904: bool
) -> _Cells:
    """The cells of a sheet part. A row with no text is skipped, so a far cell makes no empty rows."""
    out = _Cells({}, [])
    row: dict[int, str | _Raw] = {}
    mark = _Mark()
    cell = _Cell()

    def start(tag: str, attrs: dict[str, str]) -> None:
        nonlocal cell
        if mark.skip and tag != "row":
            mark.seen = mark.seen or tag in ("v", "is")
            return
        if tag == "row":
            mark.skip = len(out.rows) >= MAX_ROWS and bool(out.header)
            mark.seen = False
            raw = attrs.get("r", "")
            mark.row = int(raw) if raw.isdigit() else mark.next_row
            mark.next_row = mark.row + 1
            row.clear()
        elif tag == "c":
            found = CELL_REF.match(attrs.get("r", ""))
            column = _column(found.group(1)) if found else len(row) + 1
            cell = _Cell(attrs.get("t", "n"), attrs.get("s", "0"), column)
        elif tag == "v":
            mark.take = "v"
        elif tag == "is":
            mark.in_is = True
        elif tag == "rPh":
            mark.in_ph = True
        elif tag == "t" and mark.in_is and not mark.in_ph:
            mark.take = "inline"

    def text(data: str) -> None:
        if mark.take == "v" and len(cell.v) < MAX_CELL:
            cell.v += data
        elif mark.take == "inline" and len(cell.inline) < MAX_CELL:
            cell.inline += data

    def end(tag: str) -> None:
        if mark.skip and tag != "row":
            return
        if tag in ("v", "t"):
            mark.take = ""
        elif tag == "is":
            mark.in_is = False
        elif tag == "rPh":
            mark.in_ph = False
        elif tag == "c" and cell.column <= MAX_COLUMN_NUMBER:
            value = _value(cell, formats, epoch1904=epoch1904)
            if value != "":
                row[cell.column] = value
        elif tag == "row":
            if mark.skip:
                _count_row(out, seen=mark.seen)
            else:
                _row_done(out, mark.row, dict(row))

    try:
        _walk(archive, name, budget, start=start, end=end, text=text)
    except _Stop:
        out.counted_all = False
    return out


def _row_done(out: _Cells, number: int, row: dict[int, str | _Raw]) -> None:
    """Keep a row that has text: the first is the header, then up to 2,000 are drawn."""
    if not row or number > MAX_ROW_NUMBER:
        return
    if not out.header:
        out.header = row
        return
    _count_row(out, seen=True)
    if len(out.rows) < MAX_ROWS:
        out.rows.append((number, row))


def _count_row(out: _Cells, *, seen: bool) -> None:
    """Count a row that has a value. Past 200,000 rows the part is not read any further."""
    if not seen:
        return
    out.total += 1
    if out.total > MAX_COUNTED:
        out.total = MAX_COUNTED
        raise _Stop


def _value(cell: _Cell, formats: list[Format], *, epoch1904: bool) -> str | _Raw:
    """The text of one cell: a number as its format shows it, a string, TRUE or FALSE, an error."""
    raw = cell.v.strip()
    if cell.kind == "s":
        return _Raw(int(raw)) if raw.isdigit() else ""
    if cell.kind == "inlineStr":
        return cut(cell.inline)
    if cell.kind == "b":
        return "TRUE" if raw == "1" else "FALSE"
    if cell.kind in ("str", "e", "d"):
        return cut(cell.v)
    if not raw:
        return ""
    index = int(cell.style) if cell.style.isdigit() else 0
    fmt = formats[index] if index < len(formats) else Format()
    return shown(raw, fmt, epoch1904=epoch1904)


@dataclass
class _Shared:
    """Where the reader is in the table of shared strings."""

    index: int = -1
    in_ph: bool = False
    in_t: bool = False
    text: str = ""


def _strings(  # noqa: C901 (one handler for each tag of the part)
    archive: zipfile.ZipFile, name: str, budget: _Budget, needed: set[int]
) -> dict[int, str]:
    """The shared strings a drawn cell uses and no others, so a big table costs no memory."""
    found: dict[int, str] = {}
    at = _Shared()

    def start(tag: str, _attrs: dict[str, str]) -> None:
        if tag == "si":
            at.index += 1
            at.text = ""
        elif tag == "rPh":
            at.in_ph = True
        elif tag == "t":
            at.in_t = True

    def text(data: str) -> None:
        if at.in_t and not at.in_ph and len(at.text) < MAX_CELL:
            at.text += data

    def end(tag: str) -> None:
        if tag == "t":
            at.in_t = False
        elif tag == "rPh":
            at.in_ph = False
        elif tag == "si" and at.index in needed:
            found[at.index] = cut(at.text)

    _walk(archive, name, budget, start=start, end=end, text=text)
    return found


def _sheet(cells: _Cells, strings: dict[int, str], room: int) -> tuple[Sheet | None, str]:
    """A ``Sheet`` of the cells, with no empty leading columns, and a note when it is not drawn."""
    if not cells.header:
        return None, "The sheet is empty."

    def plain(value: str | _Raw | None) -> str:
        return (
            ""
            if value is None
            else strings.get(value.index, "")
            if isinstance(value, _Raw)
            else value
        )

    kept = [(n, r) for n, r in cells.rows if any(plain(v).strip() for v in r.values())]
    cells = replace(cells, rows=kept, total=cells.total - (len(cells.rows) - len(kept)))
    used = [c for row in (cells.header, *(r for _, r in cells.rows)) for c in row]
    first = min(used)
    last = min(max(used), first + MAX_COLUMNS - 1)
    span = range(first, last + 1)
    columns = names([plain(cells.header.get(c)) for c in span])
    keep = min(len(cells.rows), room // len(columns))
    if keep == 0 and cells.rows:
        return (
            None,
            f"Not drawn: the page is at its limit of cells. The sheet has {cells.total:,} rows.",
        )
    rows = tuple(tuple(plain(row.get(c)) for c in span) for _, row in cells.rows[:keep])
    numbers = tuple(number for number, _ in cells.rows[:keep])
    problem = f"Only {MAX_COLUMNS} columns are shown." if max(used) - first >= MAX_COLUMNS else ""
    return Sheet(tuple(columns), rows, cells.total, cells.counted_all, problem, numbers), ""


def _tabs(archive: zipfile.ZipFile, budget: _Budget) -> tuple[Tab, ...]:
    entries, epoch1904 = _workbook(archive, budget)
    relations = _relations(archive, budget)
    formats = _formats(archive, budget)
    drawn: list[tuple[_Entry, _Cells | None, str]] = []
    needed: set[int] = set()
    for entry in entries[:MAX_SHEETS]:
        kind, part = relations.get(entry.rid, ("", ""))
        if kind == "chartsheet":
            drawn.append((entry, None, "Chart sheet: not shown."))
        elif kind != "worksheet":
            drawn.append((entry, None, "This sheet cannot be read."))
        else:
            try:
                cells = _read_cells(archive, part, budget, formats, epoch1904=epoch1904)
            except (
                XlsxError,
                expat.ExpatError,
                zipfile.BadZipFile,
                zlib.error,
                ValueError,
            ) as error:
                drawn.append((entry, None, f"This sheet cannot be read: {error}."))
                continue
            drawn.append((entry, cells, ""))
            needed |= {v.index for _, r in cells.rows for v in r.values() if isinstance(v, _Raw)}
            needed |= {v.index for v in cells.header.values() if isinstance(v, _Raw)}
    strings: dict[int, str] = {}
    shared = next((p for k, p in relations.values() if k == "sharedStrings"), "")
    if needed and shared:
        try:
            strings = _strings(archive, shared, budget, needed)
        except (XlsxError, expat.ExpatError, zipfile.BadZipFile, zlib.error):
            strings = {}
    room = MAX_BOOK_CELLS
    tabs: list[Tab] = []
    for entry, cells, first_note in drawn:
        sheet = None
        note = first_note
        if cells is not None:
            sheet, note = _sheet(cells, strings, room)
            if sheet:
                room -= len(sheet.rows) * max(1, len(sheet.columns))
        tabs.append(Tab(entry.name, entry.state, sheet, note))
    return tuple(tabs)


def read_workbook(raw: bytes) -> Workbook:
    """The sheets of an ``.xlsx`` file. It never raises: a file that cannot be read is a ``problem``."""
    if raw.startswith(OLE):
        return Workbook(
            (),
            "This is an old or password protected Excel file, not an .xlsx. Save it as .xlsx without a password.",
        )
    if not raw.startswith(ZIP):
        return Workbook((), "This file is not an .xlsx workbook.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.namelist()) > MAX_ENTRIES:
                return Workbook((), "The file has too many parts to read.")
            tabs = _tabs(archive, _Budget(MAX_UNPACKED))
    except (
        XlsxError,
        expat.ExpatError,
        zipfile.BadZipFile,
        zlib.error,
        ValueError,
        OSError,
    ) as error:
        return Workbook((), f"The workbook cannot be read: {error}.")
    problem = "" if tabs else "The workbook has no sheets."
    return Workbook(tabs, problem)


def workbook_html(book: Workbook, name: str) -> str:
    """The page body: the file name, links to the sheets, and a heading and table for each."""
    parts = [f"<h1>{html.escape(name)}</h1>"]
    if book.problem:
        parts.append(f'<p class="deskc-table-note">{html.escape(book.problem)}</p>')
    if len(book.tabs) > 1:
        links = " · ".join(
            f'<a href="#sheet-{i}">{html.escape(t.name)}</a>' for i, t in enumerate(book.tabs, 1)
        )
        parts.append(f'<p class="deskc-table-note">{links}</p>')
    for index, tab in enumerate(book.tabs, 1):
        hidden = "" if tab.state == "visible" else f" ({html.escape(tab.state)})"
        parts.append(f'<h2 id="sheet-{index}">{html.escape(tab.name)}{hidden}</h2>')
        if tab.sheet:
            parts.append(table_block(tab.sheet))
        elif tab.note:
            parts.append(f'<p class="deskc-table-note">{html.escape(tab.note)}</p>')
    return "".join(parts)


def workbook_text(book: Workbook) -> str:
    """The workbook as text for the agent: a ``## name`` and tab separated rows for each sheet."""
    out: list[str] = []
    if book.problem:
        out.append(book.problem)

    def line(cells: tuple[str, ...]) -> str:
        return "\t".join(" ".join(c.split()) for c in cells)

    for tab in book.tabs:
        out.append(f"## {tab.name}")
        if tab.sheet:
            out.append(line(tab.sheet.columns))
            out.extend(line(row) for row in tab.sheet.rows)
        elif tab.note:
            out.append(tab.note)
    text = "\n".join(out)
    return text if len(text) <= MAX_SOURCE else f"{text[:MAX_SOURCE]}\n… (cut)"


@lru_cache(maxsize=4)
def _cached(path: str, mtime: int, size: int) -> Workbook:
    del mtime, size
    return read_workbook(Path(path).read_bytes())


def book_of(path: Path) -> Workbook:
    """The workbook of a file. It is read again only when the file changes."""
    stat = path.stat()
    return _cached(str(path), stat.st_mtime_ns, stat.st_size)


def book_page(path: Path) -> str:
    """The page body of an ``.xlsx`` file."""
    return workbook_html(book_of(path), path.name)


def book_source(path: Path) -> str:
    """The text of an ``.xlsx`` file for the agent."""
    return workbook_text(book_of(path))
