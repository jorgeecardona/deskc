"""Search the text of every document of a project, with room for typos."""

from __future__ import annotations

import contextlib
import re
import threading
import time
import unicodedata
import weakref
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

from deskc import pdf_text
from deskc.data import newest
from deskc.kinds import DocumentKind, kind_of
from deskc.pdf_text import PdfIndexer
from deskc.sections import anchor

if TYPE_CHECKING:
    from deskc.store import Project

MIN_QUERY = 2  # characters
MAX_QUERY = 100
MAX_WORDS = 6
MAX_RESULTS = 50
SNIPPET = 90  # characters, about
_SKIPPED = {"script", "style", "title"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
REFRESH_SECONDS = 2.0  # how often the background thread looks for changed files
YIELD_RATIO = 1.0  # the background thread sleeps this much of the time it spent on a file
TITLE_WEIGHT, HEADING_WEIGHT, BODY_WEIGHT = 3, 2, 1
# How close a word of a document is to a word of the query. An exact word is above a part of a
# word, and that is above a typo.
EXACT, PREFIX, PART, ONE_EDIT, TWO_EDITS = 1.0, 0.9, 0.7, 0.5, 0.4
MIN_PART = 3  # letters: a shorter query word is an exact word or the start of one
MIN_TYPO = 4  # letters in a query word for 1 edit
MIN_TWO_TYPOS = 8  # letters in a query word for 2 edits
MISS_ONE = 2  # words in a query from which a document may miss one
_TOKEN = re.compile(r"\w+")


@dataclass(frozen=True)
class Hit:
    """A document that holds the words of the query, or all but one of them.

    ``marks`` are ``(start, end)`` offsets in ``snippet`` of the words found there.
    """

    slug: str
    title: str
    snippet: str
    marks: tuple[tuple[int, int], ...]
    hits: int
    in_title: bool
    page: int = 0  # the page of a PDF where the first words are, 0 when there is none
    state: str = ""  # a PDF that is searched in part, or not at all: see ``deskc.pdf_text``
    heading: str = ""  # the heading the words are under, "" for the top of the document
    anchor: str = ""  # the name of that heading in an address: ``#doc/<slug>/<anchor>``


@dataclass(frozen=True)
class Section:
    """A heading of a document: where it starts in the text, and its name in an address."""

    start: int  # offset in the text of the document
    name: str
    anchor: str
    folded: str  # ``name`` as the search compares it


@dataclass
class _Head:
    """A heading as the parser finds it."""

    level: int
    part: int  # where its text begins in ``_Text.parts``
    ident: str
    words: list[str]


class _Text(HTMLParser):
    """The text of a page: no tags, no script or style, one space between blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.headings: list[str] = []
        self.heads: list[_Head] = []
        self._skip = 0
        self._heading = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self._skip += 1
        if tag in _HEADINGS:
            self._heading += 1
            ident = dict(attrs).get("id") or ""
            self.heads.append(_Head(int(tag[1]), len(self.parts), ident, []))
        self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED and self._skip:
            self._skip -= 1
        if tag in _HEADINGS and self._heading:
            self._heading -= 1
            self.headings.append(" ")
        self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)
            if self._heading:
                self.headings.append(data)
                self.heads[-1].words.append(data)


def _parse(page: str) -> _Text:
    parser = _Text()
    parser.feed(page)
    parser.close()
    return parser


def page_parts(page: str) -> tuple[str, str]:
    """Return the text of an HTML page and the text of its headings, spaces collapsed."""
    parser = _parse(page)
    return " ".join("".join(parser.parts).split()), " ".join("".join(parser.headings).split())


def _sections(parser: _Text) -> tuple[Section, ...]:
    """The headings of a parsed page, each with its place in the collapsed text.

    The anchor is the one the page gives it: its ``id``, else its words as GitHub names them,
    with ``-1`` for a second heading of one name. A first ``h1`` is the title and is left out.
    """
    found: list[Section] = []
    seen: Counter[str] = Counter()
    length = done = 0
    for number, head in enumerate(parser.heads):
        before = " ".join("".join(parser.parts[done : head.part]).split())
        length += len(before) + bool(before and length)
        done = head.part
        name = "".join(head.words).strip()
        link = anchor(name)
        ident = head.ident or (f"{link}-{seen[link]}" if seen[link] else link)
        seen[link] += 1
        if ident and name and not (number == 0 and head.level == 1):
            at = length + bool(length)
            found.append(Section(at, " ".join(name.split()), ident, fold_text(name)))
    return tuple(found)


def page_text(page: str) -> str:
    """Return the readable text of an HTML page with its spaces collapsed."""
    return page_parts(page)[0]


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


def fold_text(text: str) -> str:
    """``text`` lower-cased with no accents. Same as ``fold`` without where each letter came from."""
    return text.lower() if text.isascii() else fold(text)[0]


def edit_limit(word: str) -> int:
    """How many edits a query word may be away from a word of a document."""
    return 0 if len(word) < MIN_TYPO else 1 if len(word) < MIN_TWO_TYPOS else 2


def distance(a: str, b: str, limit: int) -> int:
    """Edits to turn ``a`` into ``b``: insert, delete, change, or swap two neighbours.

    Gives ``limit + 1`` as soon as it is clear the answer is above ``limit``.
    """
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before: list[int] | None = None
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        new = [i]
        for j, cb in enumerate(b, 1):
            best = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (ca != cb))
            if before is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                best = min(best, before[j - 2] + 1)
            new.append(best)
        if min(new) > limit:
            return limit + 1
        before, row = row, new
    return row[-1]


def words_of(query: str) -> list[str]:
    """The words to look for: folded, no repeats, at most ``MAX_WORDS``. Empty when too short."""
    query = query.strip()[:MAX_QUERY]
    if len(query) < MIN_QUERY:
        return []
    words = dict.fromkeys(fold(w)[0] for w in query.split())
    return [w for w in words if w][:MAX_WORDS]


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
    first = spans[0][0] if spans else 0
    start = max(0, first - SNIPPET // 3)
    end = min(len(text), start + SNIPPET)
    if start > 0:
        space = text.find(" ", start, first)
        start = space + 1 if space >= 0 else start
    if end < len(text):
        space = text.rfind(" ", max(spans[0][1] if spans else 0, end - 20), end)
        end = space if space >= 0 else end
    marks = tuple((s - start, min(e, end) - start) for s, e in spans if start <= s < end)
    shown = ("… " if start else "") + text[start:end] + (" …" if end < len(text) else "")
    shift = 2 if start else 0
    return shown, tuple((s + shift, e + shift) for s, e in marks)


@dataclass
class _Entry:
    """What the index keeps of one document."""

    title: str
    updated: float
    stamp: tuple[int, int, float]
    text: str
    folded: str
    folded_title: str
    words: dict[str, int]  # each word of the document and its best weight
    starts: tuple[int, ...] = ()  # PDF: where the text of each page starts in ``text``
    numbers: tuple[int, ...] = ()  # PDF: the page number of each of ``starts``
    state: str = ""  # PDF: what is known of its text
    sections: tuple[Section, ...] = ()  # its headings, none for slides and PDF


class SearchIndex:
    """The words of the documents of one project, kept until a document changes.

    A word of the query matches a word of a document when it is the same, the start of it, a
    part of it (from 3 letters), or 1 edit away (2 edits from 8 letters; two letters swapped is
    1 edit). A query word of 1 or 2 letters is the same or the start only. Words of 3 letters
    or fewer never match with an edit, so ``cat`` does not find ``car``.

    A document is found when it holds every word. With 2 or more words, a document with all
    but one of them is found too, after all the others. A word counts 3 in the title, 2 in a
    heading and 1 elsewhere, less for a part of a word and less again for a typo.
    """

    def __init__(self, pdfs: PdfIndexer | None = None) -> None:
        self._pdfs = pdfs
        self.indexing = 0  # PDFs of the project that wait to be read
        self.total = 0  # documents of the project the last time it was listed
        self.done = 0  # of those, how many the index holds in their current state
        self._lock = threading.RLock()  # the entries: held for a moment, never while reading
        self._build = threading.Lock()  # one refresh at a time
        self._worker: threading.Thread | None = None
        self._wake = threading.Event()
        self._entries: dict[str, _Entry] = {}
        self._posting: dict[str, dict[str, int]] = {}  # word -> document -> weight
        self._sorted: list[str] | None = None
        self._by_length: dict[int, list[str]] = {}
        self._near: dict[str, dict[str, float]] = {}  # query word -> words of documents
        self._found: dict[str, dict[str, float]] = {}  # query word -> document -> score

    # -- keeping the index up to date ----------------------------------------------------------

    def _listing(self, project: Project) -> dict[str, tuple[Path, tuple[int, int, float]]]:
        """Every document file and what it looks like now. Cheap: no file is read."""
        data: dict[str, float] = {}
        with contextlib.suppress(OSError):
            for folder in (project.docs / "data").iterdir():
                if folder.is_dir():
                    data[folder.name] = newest(folder)
        found: dict[str, tuple[Path, tuple[int, int, float]]] = {}
        for pattern in ("*.md", "*.html"):  # a page wins over a markdown file of the same name
            for path in project.docs.glob(pattern):
                with contextlib.suppress(OSError):
                    at = path.stat()
                    found[path.stem] = (path, (at.st_mtime_ns, at.st_size, data.get(path.stem, 0)))
        for o in project.outside().values():
            with contextlib.suppress(OSError):
                at = o.path.stat()
                ready = 0.0
                if kind_of(o.path) is DocumentKind.PDF:
                    # The state of the text is part of the stamp: the entry is built again when
                    # the background reading ends.
                    ready = float(
                        self._indexer().ask(o.path, at.st_mtime_ns, at.st_size) is not None
                    )
                found[o.id] = (o.path, (at.st_mtime_ns, at.st_size, ready))
        return found

    def _indexer(self) -> PdfIndexer:
        return self._pdfs or pdf_text.shared()

    def _read_pdf(self, path: Path, stamp: tuple[int, int, float]) -> _Entry:
        """The entry of a PDF: its name, and its text when the background reading has ended."""
        from deskc.store import load_document

        title = load_document(path).title
        found = self._indexer().ask(path, stamp[0], stamp[1])
        state = found.state if found else pdf_text.INDEXING
        pages = self._indexer().pages(path, stamp[0], stamp[1]) if found else ()
        parts: list[str] = []
        starts: list[int] = []
        numbers: list[int] = []
        at = 0
        for number, page in enumerate(pages, 1):
            if page:
                starts.append(at)
                numbers.append(number)
                parts.append(page)
                at += len(page) + 1
        text = " ".join(parts)
        words = dict.fromkeys(_TOKEN.findall(fold_text(text)), BODY_WEIGHT)
        for word in _TOKEN.findall(fold_text(title)):
            words[word] = TITLE_WEIGHT
        return _Entry(
            title,
            path.stat().st_mtime,
            stamp,
            text,
            fold_text(text),
            fold_text(title),
            words,
            tuple(starts),
            tuple(numbers),
            state,
        )

    @staticmethod
    def _read(path: Path, stamp: tuple[int, int, float]) -> _Entry:
        from deskc.store import load_document, render_page

        document = load_document(path)
        title = document.title
        parser = _parse(render_page(path))
        text = " ".join("".join(parser.parts).split())
        headings = " ".join("".join(parser.headings).split())
        words: dict[str, int] = {}
        for part, weight in (
            (text, BODY_WEIGHT),
            (headings, HEADING_WEIGHT),
            (title, TITLE_WEIGHT),
        ):
            for word in _TOKEN.findall(fold_text(part)):
                words[word] = weight  # the parts come in order of weight
        return _Entry(
            title,
            path.stat().st_mtime,
            stamp,
            text,
            fold_text(text),
            fold_text(title),
            words,
            sections=() if document.slides else _sections(parser),
        )

    def _drop(self, slug: str) -> None:
        for word in self._entries.pop(slug).words:
            posting = self._posting[word]
            del posting[slug]
            if not posting:
                del self._posting[word]
                self._sorted = None

    def _add(self, slug: str, entry: _Entry) -> None:
        self._entries[slug] = entry
        for word, weight in entry.words.items():
            if word not in self._posting:
                self._posting[word] = {}
                self._sorted = None
            self._posting[word][slug] = weight

    @property
    def building(self) -> bool:
        """True while documents of the project are not yet in the index."""
        return self.done < self.total

    def refresh(self, project: Project, pause: float = 0.0) -> None:
        """Bring the index up to date with the files of ``project``.

        Reads each new or changed document, drops the ones that are gone, and keeps the lock only
        to store a result, so a search can answer between two files. With ``pause`` above 0 it
        sleeps ``pause`` times the seconds it spent on a file, to leave the CPU to requests.
        """
        with self._build:
            listing = self._listing(project)
            stale = {
                slug
                for slug, (_, stamp) in listing.items()
                if (kept := self._entries.get(slug)) is None or kept.stamp != stamp
            }
            with self._lock:
                self.indexing = sum(
                    1 for p, st in listing.values() if kind_of(p) is DocumentKind.PDF and not st[2]
                )
                self.total = len(listing)
                self.done = len(listing) - len(stale)
                gone = set(self._entries) - set(listing)
                for slug in gone:
                    self._drop(slug)
                if gone:
                    self._near.clear()
                    self._found.clear()
            for slug in sorted(stale):
                path, stamp = listing[slug]
                began = time.perf_counter()
                try:
                    entry = (
                        self._read_pdf(path, stamp)
                        if kind_of(path) is DocumentKind.PDF
                        else self._read(path, stamp)
                    )
                except (OSError, ValueError):
                    entry = None  # gone or unreadable since it was listed
                with self._lock:
                    if entry is not None:
                        if slug in self._entries:
                            self._drop(slug)
                        self._add(slug, entry)
                        self._near.clear()
                        self._found.clear()
                    self.done += 1
                if pause:
                    time.sleep((time.perf_counter() - began) * pause + 0.0005)

    def start(self, project: Project) -> None:
        """Keep the index of ``project`` up to date in one background thread, started once."""
        with self._lock:
            if self._worker is not None:
                return
            self._worker = threading.Thread(
                target=_keep_fresh,
                args=(weakref.ref(self), project, self._wake),
                daemon=True,
                name=f"search-{project.name}",
            )
            self._worker.start()

    # -- matching ------------------------------------------------------------------------------

    def _vocabulary(self) -> list[str]:
        if self._sorted is None:
            self._sorted = sorted(self._posting)
            self._by_length = {}
            for word in self._sorted:
                self._by_length.setdefault(len(word), []).append(word)
        return self._sorted

    def _near_words(self, word: str) -> dict[str, float]:
        """The words of the documents a query word matches, each with how close it is."""
        if (kept := self._near.get(word)) is not None:
            return kept
        vocabulary = self._vocabulary()
        near: dict[str, float] = {}
        if word in self._posting:
            near[word] = EXACT
        i = bisect_left(vocabulary, word)
        while i < len(vocabulary) and vocabulary[i].startswith(word):
            near.setdefault(vocabulary[i], PREFIX)
            i += 1
        if len(word) >= MIN_PART:
            for other in vocabulary:
                if word in other:
                    near.setdefault(other, PART)
        limit = edit_limit(word)
        for length in range(len(word) - limit, len(word) + limit + 1) if limit else ():
            for other in self._by_length.get(length, ()):
                if other not in near and (d := distance(word, other, limit)) <= limit:
                    near[other] = ONE_EDIT if d <= 1 else TWO_EDITS
        self._near[word] = near
        return near

    def _scores(self, word: str) -> dict[str, float]:
        """Each document that matches a query word, with the best score of that word in it."""
        if (kept := self._found.get(word)) is not None:
            return kept
        scores: dict[str, float] = {}
        if _TOKEN.fullmatch(word):
            for other, close in self._near_words(word).items():
                for slug, weight in self._posting[other].items():
                    if (s := close * weight) > scores.get(slug, 0):
                        scores[slug] = s
        else:  # punctuation in the word: only the text as written can say
            for slug, e in self._entries.items():
                if word in e.folded_title:
                    scores[slug] = PART * TITLE_WEIGHT
                elif word in e.folded:
                    scores[slug] = PART * BODY_WEIGHT
        self._found[word] = scores
        return scores

    def _spans(self, entry: _Entry, words: list[str]) -> tuple[list[tuple[int, int]], int]:
        """Where the query words are in the text of a document, as written, merged, and how many."""
        folded, origin = fold(entry.text) if not entry.text.isascii() else (entry.folded, None)
        found: list[tuple[int, int]] = []
        for word in words:
            if not _TOKEN.fullmatch(word):
                at = folded.find(word)
                while at >= 0:
                    found.append((at, at + len(word)))
                    at = folded.find(word, at + len(word))
                continue
            near = self._near_words(word)
            for m in _TOKEN.finditer(folded):
                if (close := near.get(m.group())) is None:
                    continue
                inner = m.group().find(word) if close >= PART else -1
                start = m.start() + inner if inner >= 0 else m.start()
                found.append((start, start + len(word) if inner >= 0 else m.end()))
        found.sort()
        if origin is not None:
            found = [(origin[s], origin[e - 1] + 1) for s, e in found]
        return _merge(found), len(found)

    def _closeness(self, folded: str, words: list[str]) -> float:
        """How well a title or heading holds the query words. 0 when it holds none."""
        tokens = _TOKEN.findall(folded)
        total = 0.0
        for word in words:
            if _TOKEN.fullmatch(word):
                near = self._near_words(word)
                total += max((near.get(t, 0) for t in tokens), default=0)
            elif word in folded:
                total += EXACT if word == folded else PART
        return total

    def _section(
        self, entry: _Entry, words: list[str], spans: list[tuple[int, int]]
    ) -> Section | None:
        """The heading to open a found document at, or None for its top.

        The heading that holds the words best, if it holds them better than the title does. Else
        the top when the title holds every word, else the heading above the first word found.
        """
        if not entry.sections:
            return None
        title = self._closeness(entry.folded_title, words)
        close, _, best = max(
            (self._closeness(s.folded, words), -i, s) for i, s in enumerate(entry.sections)
        )
        if close > title:
            return best
        if not spans or all(self._closeness(entry.folded_title, [w]) for w in words):
            return None
        at = bisect_right(entry.sections, spans[0][0], key=lambda s: s.start)
        return entry.sections[at - 1] if at else None

    def pdf_states(self, project: Project) -> dict[str, str]:
        """The state of the text of each PDF of the project, by slug. Reads what is not read."""
        self.refresh(project)
        return self.states()

    def states(self) -> dict[str, str]:
        """The state of the text of each PDF the index holds, by slug. Never reads a file."""
        with self._lock:
            return {slug: e.state for slug, e in self._entries.items() if e.state}

    def search(self, project: Project, query: str) -> list[Hit]:
        """The documents that hold the words of ``query``, the best first.

        All the words first, then (with 2 words or more) the documents that miss one word.
        """
        self.refresh(project)
        return self.lookup(query)

    def lookup(self, query: str) -> list[Hit]:
        """Like ``search``, from the documents the index holds now. Never reads a file."""
        words = words_of(query)
        if not words:
            return []
        with self._lock:
            per_word = [self._scores(w) for w in words]
            count: dict[str, int] = {}
            total: dict[str, float] = {}
            for scores in per_word:
                for slug, s in scores.items():
                    count[slug] = count.get(slug, 0) + 1
                    total[slug] = total.get(slug, 0) + s
            need = len(words) - (len(words) >= MISS_ONE)
            ranked = sorted(
                (slug for slug, n in count.items() if n >= need),
                key=lambda s: (
                    count[s] < len(words),
                    -round(total[s], 6),
                    -self._entries[s].updated,
                    self._entries[s].title.lower(),
                ),
            )
            hits: list[Hit] = []
            for slug in ranked[:MAX_RESULTS]:
                e = self._entries[slug]
                spans, n = self._spans(e, words)
                under = self._section(e, words, spans)
                after = [s for s in spans if under and s[0] >= under.start]
                snippet, marks = snippet_of(e.text, after or spans)
                in_title = any(
                    word in e.folded_title
                    if not _TOKEN.fullmatch(word)
                    else any(t in self._near_words(word) for t in _TOKEN.findall(e.folded_title))
                    for word in words
                )
                page = (
                    e.numbers[bisect_right(e.starts, spans[0][0]) - 1] if spans and e.starts else 0
                )
                state = e.state if e.state != pdf_text.INDEXED else ""
                heading, link = (under.name, under.anchor) if under else ("", "")
                hits.append(
                    Hit(slug, e.title, snippet, marks, n, in_title, page, state, heading, link)
                )
            return hits


_ONE_AT_A_TIME = threading.Lock()  # the hub builds the index of one project at a time


def _keep_fresh(index: weakref.ref[SearchIndex], project: Project, wake: threading.Event) -> None:
    """Refresh an index now and then, until nothing refers to it any more."""
    while (found := index()) is not None:
        with _ONE_AT_A_TIME, contextlib.suppress(Exception):  # the next round tries again
            found.refresh(project, YIELD_RATIO)
        del found
        wake.wait(REFRESH_SECONDS)
        wake.clear()
