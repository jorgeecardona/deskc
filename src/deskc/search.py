"""Search the text of every document of a project."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from deskc.store import Document, Project

MIN_QUERY = 2  # characters
MAX_QUERY = 100
MAX_WORDS = 6
MAX_RESULTS = 50
SNIPPET = 90  # characters, about
_SKIPPED = {"script", "style", "title"}


@dataclass(frozen=True)
class Hit:
    """A document that holds every word of the query.

    ``marks`` are ``(start, end)`` offsets in ``snippet`` of the words found there.
    """

    slug: str
    title: str
    snippet: str
    marks: tuple[tuple[int, int], ...]
    hits: int
    in_title: bool


class _Text(HTMLParser):
    """The text of a page: no tags, no script or style, one space between blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:  # noqa: ARG002
        if tag in _SKIPPED:
            self._skip += 1
        self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED and self._skip:
            self._skip -= 1
        self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def page_text(page: str) -> str:
    """Return the readable text of an HTML page with its spaces collapsed."""
    parser = _Text()
    parser.feed(page)
    parser.close()
    return " ".join("".join(parser.parts).split())


def fold(text: str) -> tuple[str, list[int]]:
    """Return ``text`` lower-cased with no accents, and for each character where it came from."""
    out: list[str] = []
    origin: list[int] = []
    for i, char in enumerate(text):
        plain = "".join(
            c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c)
        )
        for c in plain.lower():
            out.append(c)
            origin.append(i)
    return "".join(out), origin


def words_of(query: str) -> list[str]:
    """The words to look for: folded, no repeats, at most ``MAX_WORDS``. Empty when too short."""
    query = query.strip()[:MAX_QUERY]
    if len(query) < MIN_QUERY:
        return []
    words = dict.fromkeys(fold(w)[0] for w in query.split())
    return [w for w in words if w][:MAX_WORDS]


def _spans(folded: str, words: list[str]) -> list[tuple[int, int]]:
    """Where each word occurs in ``folded``, sorted, as ``(start, end)``."""
    found: list[tuple[int, int]] = []
    for word in words:
        at = folded.find(word)
        while at >= 0:
            found.append((at, at + len(word)))
            at = folded.find(word, at + len(word))
    return sorted(found)


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def snippet_of(text: str, spans: list[tuple[int, int]]) -> tuple[str, tuple[tuple[int, int], ...]]:
    """About ``SNIPPET`` characters of ``text`` around the first span, cut between words."""
    first = spans[0][0]
    start = max(0, first - SNIPPET // 3)
    end = min(len(text), start + SNIPPET)
    if start > 0:
        space = text.find(" ", start, first)
        start = space + 1 if space >= 0 else start
    if end < len(text):
        space = text.rfind(" ", max(spans[0][1], end - 20), end)
        end = space if space >= 0 else end
    marks = tuple((s - start, min(e, end) - start) for s, e in spans if s >= start and s < end)
    shown = ("… " if start else "") + text[start:end] + (" …" if end < len(text) else "")
    shift = 2 if start else 0
    return shown, tuple((s + shift, e + shift) for s, e in marks)


class SearchIndex:
    """The text of the documents of one project, kept until a document changes."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, str, str, list[int]]] = {}

    def _text(self, project: Project, doc: Document) -> tuple[str, str, list[int]]:
        kept = self._cache.get(doc.slug)
        if kept and kept[0] == doc.updated:
            return kept[1:]
        text = page_text(project.render_document(doc.slug))
        folded, origin = fold(text)
        self._cache[doc.slug] = (doc.updated, text, folded, origin)
        return text, folded, origin

    def search(self, project: Project, query: str) -> list[Hit]:
        """The documents that hold every word of ``query``, the best first."""
        words = words_of(query)
        if not words:
            return []
        docs = project.load_documents()
        for gone in set(self._cache) - {d.slug for d in docs}:
            del self._cache[gone]
        hits: list[Hit] = []
        for doc in docs:
            try:
                text, folded, origin = self._text(project, doc)
            except (OSError, ValueError):
                continue  # gone or unreadable since it was listed
            if not all(w in folded for w in words):
                continue
            spans = _spans(folded, words)
            # Back to the offsets of the text as written.
            real = _merge([(origin[s], origin[e - 1] + 1) for s, e in spans])
            snippet, marks = snippet_of(text, real)
            title = fold(doc.title)[0]
            hits.append(
                Hit(doc.slug, doc.title, snippet, marks, len(spans), any(w in title for w in words))
            )
        hits.sort(key=lambda h: (not h.in_title, -h.hits, h.title.lower()))
        return hits[:MAX_RESULTS]
