"""Data files of a document: JSON, JSONL and CSV that its React blocks and scripts read by name.

The files sit in ``product/docs/data/<document>/``. The page gets all of them inside itself, so
it needs no request and no permission, in its own tab or in print.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from pathlib import Path
from typing import cast

from deskc.react import has_react
from deskc.reports import START

MAX_TOTAL = 2 * 1024 * 1024  # all the files of one document
MAX_ROWS = 50_000
FILE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}\.(json|jsonl|csv)$")
NUMBER = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
SAFE_INTEGER = 2**53

type Value = str | float | int | None
type Row = dict[str, Value]


def check_data_name(name: str) -> str:
    """Return ``name`` if it is a data file name, such as ``sales.csv``, else raise ``ValueError``."""
    if not FILE_NAME.match(name):
        raise ValueError(
            f"a data file name is lower case letters, digits and dashes, then .json, .jsonl or .csv: {name!r}"
        )
    return name


def cell(text: str) -> Value:
    """One CSV cell: a number when it looks like one, None when empty, else the text.

    Text such as ``007`` and numbers a script cannot hold exactly stay text. Dates and words
    such as ``true`` stay text too.
    """
    text = text.strip()
    if not text:
        return None
    if not NUMBER.match(text):
        return text
    if re.fullmatch(r"-?\d+", text):
        return int(text) if abs(int(text)) < SAFE_INTEGER else text
    number = float(text)
    return number if math.isfinite(number) else text


def parse_table(text: str) -> list[Row]:
    """Rows of a CSV text as objects keyed by the header row.

    Raises:
        ValueError: With no header, an empty or repeated column name, a row longer than the
            header, or more than 50,000 rows.
    """
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff")))
    header = next((row for row in reader if any(c.strip() for c in row)), None)
    if header is None:
        raise ValueError("the file has no header row")
    columns = [c.strip() for c in header]
    if "" in columns or len(set(columns)) != len(columns):
        raise ValueError("the header row needs a different, non-empty name for every column")
    rows: list[Row] = []
    for row in reader:
        if not any(c.strip() for c in row):
            continue
        if len(row) > len(columns):
            raise ValueError(f"line {reader.line_num} has more cells than the header")
        if len(rows) >= MAX_ROWS:
            raise ValueError(f"the file has more than {MAX_ROWS} rows")
        padded = [*row, *[""] * (len(columns) - len(row))]
        rows.append({name: cell(value) for name, value in zip(columns, padded, strict=True)})
    return rows


def parse_jsonl(text: str) -> list[Row]:
    """Rows of a JSONL text: one JSON object per line. Blank lines are skipped.

    Raises:
        ValueError: With the line number of a line that is not a JSON object, or with more than
            50,000 rows.
    """
    rows: list[Row] = []
    for number, line in enumerate(text.removeprefix("\ufeff").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line, parse_constant=_no_constant)
            json.dumps(value, allow_nan=False)
        except ValueError as error:
            raise ValueError(f"line {number} is not JSON: {error}") from error
        if type(value) is not dict:
            raise ValueError(f"line {number} is not a JSON object")
        if len(rows) >= MAX_ROWS:
            raise ValueError(f"the file has more than {MAX_ROWS} rows")
        rows.append(cast("Row", value))
    return rows


def parse_data(name: str, text: str) -> object:
    """The value of data file ``name``: JSON as written, CSV and JSONL as rows.

    Raises:
        ValueError: If the text does not parse.
    """
    if check_data_name(name).endswith(".csv"):
        return parse_table(text)
    if name.endswith(".jsonl"):
        return parse_jsonl(text)
    try:
        value = json.loads(text.removeprefix("\ufeff"), parse_constant=_no_constant)
        json.dumps(value, allow_nan=False)  # a number such as 1e999 is not finite
    except json.JSONDecodeError as error:
        raise ValueError(f"{name} is not JSON: {error}") from error
    except ValueError as error:
        raise ValueError(f"{name} has a number that is too large: {error}") from error
    return value


def _no_constant(name: str) -> None:
    raise ValueError(f"{name} is not allowed in JSON")


def data_files(folder: Path) -> list[Path]:
    """The data files in ``folder``, by name. Empty when it does not exist.

    A link is never followed: a cloned repository must not show a file of this computer.
    """
    if folder.is_symlink() or folder.parent.is_symlink() or not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.iterdir()
        if FILE_NAME.match(p.name) and p.is_file() and not p.is_symlink()
    )


def data_stamp(folder: Path) -> str:
    """A short text that changes when a data file is added, changed or removed. "" with none."""
    files = data_files(folder)
    if not files:
        return ""
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return "\n" + digest.hexdigest()[:16]


def newest(folder: Path) -> float:
    """The latest modification time of the data files in ``folder``, 0 with none."""
    return max((p.stat().st_mtime for p in data_files(folder)), default=0.0)


INLINE = """<script>window.deskcData=((files) => (name) => {{
  if (!Object.hasOwn(files, name))
    throw new Error(`no data file "${{name}}". The document has: ${{Object.keys(files).join(", ")}}`);
  if (files[name]?.deskcError) throw new Error(`${{name}}: ${{files[name].deskcError}}`);
  return files[name];
}})({files});</script>"""


def inline_data(folder: Path) -> str:
    """A ``<script>`` that defines ``window.deskcData(name)`` for the files in ``folder``.

    Returns "" when there are none. A file that does not parse reports its error when read.
    """
    found: dict[str, object] = {}
    for path in data_files(folder):
        try:
            found[path.name] = parse_data(path.name, path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as error:
            found[path.name] = {"deskcError": str(error)}
    if not found:
        return ""
    text = json.dumps(found, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    # Inside a script element, "<" could start a closing tag or a comment.
    text = text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return INLINE.format(files=text)


def with_data(page: str, folder: Path, *, needed: bool | None = None) -> str:
    """``page`` with its data files first, so a script that runs while the page loads has them.

    Only a page that needs them gets them: ``needed``, or by default a page with a script or a
    React block. The server asks before it adds its own scripts.
    """
    if not (needed if needed is not None else "<script" in page or has_react(page)):
        return page
    script = inline_data(folder)
    if not script:
        return page
    found = START.match(page)  # after the charset, which the browser looks for early
    cut = found.end() if found else 0
    return page[:cut] + script + page[cut:]
