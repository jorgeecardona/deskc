"""The history of a document: versions of its text, kept in the hub's state folder (DK-20).

A version is the text at the end of one run of edits by one author. Edits by the same author
less than ``WINDOW_SECONDS`` apart share one version, so ten patches make one row. A named
version, and a restore, always stay a version of their own and are never thinned.

One JSON file per document holds its versions, text compressed. It lives under the state
folder (``DESKC_STATE``), not in the repository, so a commit never publishes a draft.
"""

from __future__ import annotations

import base64
import difflib
import gzip
import json
import time
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

WINDOW_SECONDS = 600.0  # edits by one author closer than this make one version
KEEP_ALL_SECONDS = 30 * 86400.0  # versions younger than this are all kept
MAX_UNNAMED = 300  # the most versions a document keeps that nobody named
CONTEXT = 3  # unchanged lines shown around a change
MAX_NAME = 80


@dataclass(frozen=True)
class Version:
    """One version: the text at the end of one run of edits by one author."""

    number: int
    started: float  # first edit of the run, as a Unix time
    ended: float  # last edit of the run
    author: str  # the agent's client name, "person", or "file" for an edit outside deskc
    edits: int = 1  # how many writes and patches the version holds
    name: str | None = None  # set by naming the version; a named version is never deleted
    kind: str = "edit"  # "edit" or "restore"
    restored_from: int | None = None
    html: bool = False  # the text is an HTML document, not markdown


@dataclass(frozen=True)
class DiffLine:
    """One line of a comparison: ``op`` is " " (same), "+" (added), "-" (removed) or "~" (gap)."""

    op: str
    text: str


def diff_lines(before: str, after: str) -> list[DiffLine]:
    """Return the lines of ``after`` against ``before``, with ``CONTEXT`` lines around changes.

    A run of unchanged lines longer than the context becomes one "~" line that says how many.
    """
    a, b = before.splitlines(), after.splitlines()
    out: list[DiffLine] = []
    opcodes = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    for n, (tag, a1, a2, b1, b2) in enumerate(opcodes):
        if tag == "equal":
            same = b[b1:b2]
            head = CONTEXT if n > 0 else 0
            tail = CONTEXT if n < len(opcodes) - 1 else 0
            if len(same) <= head + tail + 1:
                out += [DiffLine(" ", line) for line in same]
                continue
            out += [DiffLine(" ", line) for line in same[:head]]
            hidden = len(same) - head - tail
            out.append(DiffLine("~", f"{hidden} unchanged lines"))
            out += [DiffLine(" ", line) for line in same[len(same) - tail :]]
        else:
            out += [DiffLine("-", line) for line in a[a1:a2]]
            out += [DiffLine("+", line) for line in b[b1:b2]]
    return out


def _pack(text: str) -> str:
    return base64.b64encode(gzip.compress(text.encode(), mtime=0)).decode("ascii")


def _unpack(data: str) -> str:
    return gzip.decompress(base64.b64decode(data)).decode()


def _day(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).strftime("%Y-%m-%d")


class History:
    """The versions of the documents of one project, in one folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def _file(self, slug: str) -> Path:
        return self.folder / f"{quote(slug, safe='')}.json"

    def _load(self, slug: str) -> list[tuple[Version, str]]:
        try:
            raw: Any = json.loads(self._file(slug).read_text())
        except (OSError, ValueError):
            return []
        return [(Version(**_fields(v)), _unpack(v["text"])) for v in raw]

    def _save(self, slug: str, items: list[tuple[Version, str]]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._file(slug)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(json.dumps([{**asdict(v), "text": _pack(t)} for v, t in items]))
        tmp.replace(path)

    def versions(self, slug: str) -> list[Version]:
        """The versions of ``slug``, oldest first."""
        return [v for v, _ in self._load(slug)]

    def text(self, slug: str, number: int) -> str:
        """The text of version ``number``. Raises ``KeyError`` if there is no such version."""
        for v, text in self._load(slug):
            if v.number == number:
                return text
        raise KeyError(number)

    def record(  # noqa: PLR0913 (what a version holds)
        self,
        slug: str,
        text: str,
        author: str,
        *,
        html: bool = False,
        restored_from: int | None = None,
        now: float | None = None,
    ) -> Version | None:
        """Keep ``text`` as the newest text of ``slug``. Returns None when nothing changed.

        It joins the last version when the author is the same, the last one is an unnamed edit,
        and less than ``WINDOW_SECONDS`` passed. A restore always starts a version.
        """
        at = time.time() if now is None else now
        items = self._load(slug)
        if items and items[-1][1] == text and restored_from is None:
            return None
        kind = "edit" if restored_from is None else "restore"
        if items:
            last, _ = items[-1]
            if (
                kind == "edit"
                and last.kind == "edit"
                and last.name is None
                and last.author == author
                and at - last.ended < WINDOW_SECONDS
            ):
                joined = replace(last, ended=at, edits=last.edits + 1, html=html)
                items[-1] = (joined, text)
                self._save(slug, self._thin(items, at))
                return joined
        number = items[-1][0].number + 1 if items else 1
        made = Version(number, at, at, author, 1, None, kind, restored_from, html)
        items.append((made, text))
        self._save(slug, self._thin(items, at))
        return made

    def name(self, slug: str, number: int, name: str) -> Version:
        """Give version ``number`` a name (an empty name takes it away). Returns the version.

        Raises:
            KeyError: there is no such version.
            ValueError: the name is longer than ``MAX_NAME`` characters.
        """
        label = " ".join(name.split())
        if len(label) > MAX_NAME:
            raise ValueError(f"a version name has at most {MAX_NAME} characters")
        items = self._load(slug)
        for n, (v, text) in enumerate(items):
            if v.number == number:
                named = replace(v, name=label or None)
                items[n] = (named, text)
                self._save(slug, items)
                return named
        raise KeyError(number)

    @staticmethod
    def _thin(items: list[tuple[Version, str]], now: float) -> list[tuple[Version, str]]:
        """Apply the retention rule: see ``README.md``, "Document history"."""
        old = now - KEEP_ALL_SECONDS
        newest_of_day: dict[str, int] = {}
        for v, _ in items:
            if v.name is None and v.ended < old:
                newest_of_day[_day(v.ended)] = v.number
        kept = [
            (v, t)
            for v, t in items
            if v.name is not None or v.ended >= old or newest_of_day.get(_day(v.ended)) == v.number
        ]
        unnamed = [v.number for v, _ in kept if v.name is None]
        drop = set(unnamed[: max(0, len(unnamed) - MAX_UNNAMED)])
        return [(v, t) for v, t in kept if v.number not in drop]


def _fields(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: raw[k] for k in Version.__dataclass_fields__ if k in raw}
