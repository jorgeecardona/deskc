"""The text of PDF files, read once in the background and kept on disk, for the search (DK-28).

``PdfIndexer`` reads one PDF at a time on a thread of its own, so a search or a board refresh
never waits for a file. The text of each file is kept as gzip JSON in the state folder under
``pdf-text/``, named by the file path, ``mtime_ns`` and size. A file that changes gets a new name,
so old text is never used. A PDF that cannot be read is kept as a state, not as an error.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import json
import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from deskc.kinds import SPECS, DocumentKind

INDEXED = "indexed"
INDEXING = "indexing"
SCANNED = "scanned"  # no text on any page: the file is pictures
PROTECTED = "protected"  # needs a password
BROKEN = "broken"
TOO_LARGE = "too large"
PARTIAL = "partial"  # a limit stopped the reading: the pages read are searched

MAX_PAGES = 3000
BUDGET_SECONDS = 60.0
MAX_BYTES = SPECS[DocumentKind.PDF].max_bytes
CACHE_FOLDER = "pdf-text"

_log = logging.getLogger("deskc.pdf_text")


@dataclass(frozen=True)
class PdfText:
    """What is known of the text of one PDF.

    ``pages`` are the texts of the pages read, with spaces collapsed. ``total`` is the number of
    pages of the file, and may be more than ``len(pages)`` when ``state`` is ``partial``.
    """

    state: str
    pages: tuple[str, ...] = ()
    total: int = 0


def extract(
    path: Path,
    *,
    max_pages: int = MAX_PAGES,
    budget: float = BUDGET_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> PdfText:
    """Read the text of the PDF at ``path``. Never raises: a bad file is a state.

    Stops after ``max_pages`` pages or ``budget`` seconds and gives the pages read, as
    ``partial``. A file with no text on the pages read is ``scanned``.
    """
    try:
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            return PdfText(PROTECTED)
        pages = reader.pages
        total = len(pages)
        started = clock()
        texts: list[str] = []
        stopped = False
        for number in range(total):
            if number >= max_pages or clock() - started > budget:
                stopped = True
                break
            try:
                texts.append(" ".join((pages[number].extract_text() or "").split()))
            except Exception:  # noqa: BLE001  one bad page does not hide the others
                texts.append("")
    except Exception as error:  # noqa: BLE001  pypdf raises many kinds, and DependencyError
        _log.info("PDF not read: %s: %s", path.name, error)
        # An encrypted file that needs a package deskc does not install is not readable either.
        return PdfText(PROTECTED if type(error).__name__ == "DependencyError" else BROKEN)
    if not any(texts):
        return PdfText(SCANNED, (), total)
    return PdfText(PARTIAL if stopped else INDEXED, tuple(texts), total)


def _file(folder: Path, path: Path, mtime_ns: int, size: int) -> Path:
    key = hashlib.sha256(str(path).encode()).hexdigest()[:24]
    return folder / f"{key}-{mtime_ns}-{size}.json.gz"


def _store(file: Path, found: PdfText) -> bool:
    """Write ``found`` as the cache file, and remove the older ones of the same path."""
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        data = {"state": found.state, "pages": list(found.pages), "total": found.total}
        temp = file.with_suffix(".tmp")
        temp.write_bytes(gzip.compress(json.dumps(data).encode(), 6))
        temp.replace(file)
        prefix = file.name.split("-", 1)[0]
        for old in file.parent.glob(f"{prefix}-*.json.gz"):
            if old != file:
                old.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def _load(file: Path) -> PdfText | None:
    try:
        data = json.loads(gzip.decompress(file.read_bytes()))
        return PdfText(str(data["state"]), tuple(data["pages"]), int(data["total"]))
    except (OSError, ValueError, KeyError, TypeError, EOFError):
        return None  # missing or damaged: read the PDF again


def _state_folder() -> Path:
    from deskc.hub import state_dir

    return state_dir() / CACHE_FOLDER


class PdfIndexer:
    """Reads PDFs one at a time in the background and answers from what it has read."""

    def __init__(
        self,
        folder: Callable[[], Path] = _state_folder,
        reader: Callable[[Path], PdfText] = extract,
    ) -> None:
        self._folder = folder
        self._reader = reader
        self._lock = threading.Lock()
        self._known: dict[Path, tuple[tuple[int, int], PdfText]] = {}
        self._queue: queue.Queue[tuple[Path, int, int]] = queue.Queue()
        self._queued: set[tuple[Path, int, int]] = set()
        self._thread: threading.Thread | None = None

    def ask(self, path: Path, mtime_ns: int, size: int) -> PdfText | None:
        """The state of the PDF without its pages, or None while it waits to be read.

        The first call for a file or a change of it queues the file. A file over the size limit
        is ``too large`` at once and is never read.
        """
        if size > MAX_BYTES:
            return PdfText(TOO_LARGE)
        with self._lock:
            kept = self._known.get(path)
            if kept and kept[0] == (mtime_ns, size):
                return PdfText(kept[1].state, (), kept[1].total)
            job = (path, mtime_ns, size)
            if job not in self._queued:
                self._queued.add(job)
                self._queue.put(job)
                self._start()
        return None

    def pages(self, path: Path, mtime_ns: int, size: int) -> tuple[str, ...]:
        """The pages of a PDF that ``ask`` has answered for. Empty when there is no text."""
        with self._lock:
            kept = self._known.get(path)
            if kept and kept[0] == (mtime_ns, size) and kept[1].pages:
                return kept[1].pages
        found = _load(_file(self._folder(), path, mtime_ns, size))
        return found.pages if found else ()

    def waiting(self) -> int:
        """How many PDFs are queued or being read."""
        with self._lock:
            return len(self._queued)

    def wait(self, timeout: float = 30.0) -> bool:
        """Block until the queue is empty. For tests and tools, never for a request."""
        end = time.monotonic() + timeout
        while self.waiting() and time.monotonic() < end:
            time.sleep(0.01)
        return not self.waiting()

    def _start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="deskc-pdf-text", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while True:
            try:
                job = self._queue.get(timeout=5)
            except queue.Empty:
                with self._lock:
                    if self._queue.empty():
                        self._thread = None
                        return
                continue
            path, mtime_ns, size = job
            found: PdfText
            try:
                found = self._read(path, mtime_ns, size)
            except Exception:  # noqa: BLE001  the hub never stops for one file
                _log.exception("PDF not read: %s", path)
                found = PdfText(BROKEN)
            with self._lock:
                self._known[path] = ((mtime_ns, size), found)
                self._queued.discard(job)

    def _read(self, path: Path, mtime_ns: int, size: int) -> PdfText:
        file = _file(self._folder(), path, mtime_ns, size)
        cached = _load(file)
        if cached is not None:
            return PdfText(cached.state, (), cached.total)
        found = self._reader(path)
        # The pages stay in memory only when they cannot be written to disk.
        return PdfText(found.state, (), found.total) if _store(file, found) else found


_shared_indexer: PdfIndexer | None = None


def shared() -> PdfIndexer:
    """The one indexer of the hub: at most one PDF is read at a time across projects."""
    global _shared_indexer  # noqa: PLW0603
    if _shared_indexer is None:
        _shared_indexer = PdfIndexer()
    return _shared_indexer


with contextlib.suppress(Exception):
    logging.getLogger("pypdf").setLevel(logging.ERROR)
