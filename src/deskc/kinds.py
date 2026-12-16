"""The kinds of document deskc shows, and what is different about each one.

``SPECS`` is the one table of these facts. The hub reads it, and the board page gets it from
``/api/board``. Slides and read-only are not kinds: slides is a setting of a markdown or HTML
document, and read-only comes from the folder a file is read from.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from deskc.spreadsheet import LINES, SHEETS
from deskc.xlsx import BOOK


class DocumentKind(StrEnum):
    """What a document file is. The value is the ``format`` string of the API."""

    MARKDOWN = "markdown"
    HTML = "html"
    NOTEBOOK = "notebook"
    PDF = "pdf"
    TABLE = "table"


class Keep(StrEnum):
    """What the board puts back when an open page is loaded again."""

    SCROLL = "scroll"
    SHEET = "sheet"  # the tab of a workbook
    SLIDE = "slide"  # the slide of a document shown as slides


@dataclass(frozen=True)
class DocumentSpec:
    """The facts of one kind of document."""

    suffixes: tuple[str, ...]
    max_bytes: int  # the largest file read from a space; 0 when a space does not read the kind
    keeps: tuple[Keep, ...]
    label: str  # the filter chip of the list that shows the kind
    can_save_pdf: bool = True


SPECS: Mapping[DocumentKind, DocumentSpec] = MappingProxyType(
    {
        DocumentKind.MARKDOWN: DocumentSpec(
            (".md",), 2_000_000, (Keep.SCROLL, Keep.SLIDE), "Notes"
        ),
        DocumentKind.HTML: DocumentSpec((".html",), 0, (Keep.SCROLL, Keep.SLIDE), "Notes"),
        DocumentKind.NOTEBOOK: DocumentSpec((".ipynb",), 5_000_000, (Keep.SCROLL,), "Notebooks"),
        DocumentKind.PDF: DocumentSpec(
            (".pdf",), 50_000_000, (Keep.SCROLL,), "PDF", can_save_pdf=False
        ),
        DocumentKind.TABLE: DocumentSpec(
            (*SHEETS, BOOK, *LINES), 5_000_000, (Keep.SCROLL, Keep.SHEET), "Tables"
        ),
    }
)

_KIND_BY_SUFFIX = {suffix: kind for kind, spec in SPECS.items() for suffix in spec.suffixes}

# The file endings a space of deskc.toml can name.
SPACE_SUFFIXES = tuple(s for spec in SPECS.values() if spec.max_bytes for s in spec.suffixes)


def kind_of(path: Path) -> DocumentKind:
    """The kind of the file at ``path``. A file ending that no spec names is read as markdown."""
    return _KIND_BY_SUFFIX.get(path.suffix, DocumentKind.MARKDOWN)


def space_limit(suffix: str) -> int:
    """The largest file with this ending that a space reads, in bytes. 0: it is not read."""
    kind = _KIND_BY_SUFFIX.get(suffix)
    return SPECS[kind].max_bytes if kind else 0
