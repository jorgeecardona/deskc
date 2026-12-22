"""The search finds words inside the text of a PDF, read in the background (DK-28)."""

from __future__ import annotations

import gzip
import http.client
import json
import os
import threading
import time
from pathlib import Path

import pytest

from deskc import pdf_text
from deskc.pdf_text import PdfIndexer, PdfText, extract
from deskc.search import SearchIndex
from deskc.store import Project


def make_pdf(path: Path, pages: list[str]) -> Path:
    """Write a PDF whose page ``n`` shows ``pages[n]`` in Helvetica. An empty text is a blank page."""
    objects: list[bytes] = []
    count = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(count))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode())
    font = 3 + 2 * count
    for i, text in enumerate(pages):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        stream = f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode() if text else b""
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    )
    path.write_bytes(out)
    return path


def get(port: int, host: str, path: str) -> http.client.HTTPResponse:
    """GET ``path`` from the hub on this machine, as the page ``host`` (no DNS needed)."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    connection.request("GET", path, headers={"Host": host})
    return connection.getresponse()


@pytest.fixture
def indexer(tmp_path: Path) -> PdfIndexer:
    return PdfIndexer(folder=lambda: tmp_path / "state" / "pdf-text")


@pytest.fixture
def project(tmp_path: Path) -> Project:
    root = tmp_path / "repo"
    (root / "papers").mkdir(parents=True)
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "papers"\npath = "papers"\ninclude = "*.pdf"\n'
    )
    return Project("shop", root)


def papers(project: Project) -> Path:
    return project.root / "papers"


def test_the_text_of_each_page_is_read(tmp_path: Path) -> None:
    found = extract(make_pdf(tmp_path / "a.pdf", ["First page", "Second   page"]))
    assert found == PdfText("indexed", ("First page", "Second page"), 2)


def test_a_pdf_with_no_text_is_scanned(tmp_path: Path) -> None:
    found = extract(make_pdf(tmp_path / "blank.pdf", ["", ""]))
    assert (found.state, found.pages, found.total) == ("scanned", (), 2)


def test_a_broken_file_is_a_state_not_an_error(tmp_path: Path) -> None:
    good = make_pdf(tmp_path / "a.pdf", ["Hello world"])
    cut = tmp_path / "cut.pdf"
    cut.write_bytes(good.read_bytes()[:60])
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"this is not a pdf at all")
    assert extract(cut).state == "broken"
    assert extract(junk).state == "broken"
    assert extract(tmp_path / "missing.pdf").state == "broken"


def test_a_pdf_with_a_password_is_protected(tmp_path: Path) -> None:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(make_pdf(tmp_path / "a.pdf", ["Secret words"])))
    try:
        writer.encrypt("pw", algorithm="RC4-128")
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"pypdf cannot write an encrypted file here: {error}")
    locked = tmp_path / "locked.pdf"
    with locked.open("wb") as handle:
        writer.write(handle)
    assert extract(locked).state == "protected"


def test_a_page_limit_stops_the_reading_and_marks_it_partial(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "long.pdf", [f"page{n}" for n in range(1, 8)])
    found = extract(pdf, max_pages=3)
    assert (found.state, found.pages, found.total) == ("partial", ("page1", "page2", "page3"), 7)


def test_a_time_budget_stops_the_reading_and_marks_it_partial(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "long.pdf", [f"page{n}" for n in range(1, 8)])
    now = iter(range(0, 1000, 20))  # each look at the clock is 20 seconds later
    found = extract(pdf, budget=60, clock=lambda: float(next(now)))
    assert found.state == "partial"
    assert found.pages == ("page1", "page2", "page3")


def test_the_limits_of_the_hub_are_the_ones_of_the_design() -> None:
    assert (pdf_text.MAX_PAGES, pdf_text.BUDGET_SECONDS, pdf_text.MAX_BYTES) == (
        3000,
        60.0,
        50_000_000,
    )


def test_a_file_over_the_size_limit_is_too_large_and_never_read(tmp_path: Path) -> None:
    calls: list[Path] = []

    def reader(path: Path) -> PdfText:
        calls.append(path)
        return PdfText("x")

    indexer = PdfIndexer(folder=lambda: tmp_path, reader=reader)
    path = tmp_path / "big.pdf"
    assert indexer.ask(path, 1, pdf_text.MAX_BYTES + 1) == PdfText("too large")
    assert indexer.waiting() == 0
    assert calls == []


def test_the_text_is_cached_on_disk_by_path_mtime_and_size(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", ["Cached words"])
    at = pdf.stat()
    calls: list[Path] = []

    def reader(path: Path) -> PdfText:
        calls.append(path)
        return extract(path)

    folder = tmp_path / "state" / "pdf-text"
    first = PdfIndexer(folder=lambda: folder, reader=reader)
    assert first.ask(pdf, at.st_mtime_ns, at.st_size) is None  # queued: not read in this call
    assert first.wait()
    assert first.ask(pdf, at.st_mtime_ns, at.st_size) == PdfText("indexed", (), 1)
    assert first.pages(pdf, at.st_mtime_ns, at.st_size) == ("Cached words",)
    [cache] = list(folder.glob("*.json.gz"))
    assert f"-{at.st_mtime_ns}-{at.st_size}" in cache.name
    assert "Cached words" in gzip.decompress(cache.read_bytes()).decode()
    # A new indexer is a restart of the hub: it reads the cache, not the PDF.
    second = PdfIndexer(folder=lambda: folder, reader=reader)
    second.ask(pdf, at.st_mtime_ns, at.st_size)
    assert second.wait()
    assert len(calls) == 1
    assert second.pages(pdf, at.st_mtime_ns, at.st_size) == ("Cached words",)


def test_the_cache_is_rebuilt_when_the_file_changes(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", ["Old words"])
    folder = tmp_path / "pdf-text"
    indexer = PdfIndexer(folder=lambda: folder)
    at = pdf.stat()
    indexer.ask(pdf, at.st_mtime_ns, at.st_size)
    assert indexer.wait()
    make_pdf(pdf, ["New words here"])
    os.utime(pdf, ns=(at.st_atime_ns, at.st_mtime_ns + 5_000_000_000))
    after = pdf.stat()
    assert indexer.ask(pdf, after.st_mtime_ns, after.st_size) is None
    assert indexer.wait()
    assert indexer.pages(pdf, after.st_mtime_ns, after.st_size) == ("New words here",)
    assert len(list(folder.glob("*.json.gz"))) == 1  # the old file was removed


def test_a_damaged_cache_file_is_read_again(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", ["Again"])
    folder = tmp_path / "pdf-text"
    at = pdf.stat()
    PdfIndexer(folder=lambda: folder).ask(pdf, at.st_mtime_ns, at.st_size)
    first = PdfIndexer(folder=lambda: folder)
    first.ask(pdf, at.st_mtime_ns, at.st_size)
    assert first.wait()
    [cache] = list(folder.glob("*.json.gz"))
    cache.write_bytes(b"not gzip")
    second = PdfIndexer(folder=lambda: folder)
    second.ask(pdf, at.st_mtime_ns, at.st_size)
    assert second.wait()
    assert second.pages(pdf, at.st_mtime_ns, at.st_size) == ("Again",)


def test_the_reading_runs_on_another_thread_and_one_file_at_a_time(tmp_path: Path) -> None:
    release = threading.Event()
    running = 0
    most = 0
    names: set[str] = set()
    lock = threading.Lock()

    def reader(path: Path) -> PdfText:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
            names.add(threading.current_thread().name)
        release.wait(5)
        with lock:
            running -= 1
        return PdfText("indexed", ("words",), 1)

    indexer = PdfIndexer(folder=lambda: tmp_path / "c", reader=reader)
    for n in range(3):
        assert indexer.ask(tmp_path / f"{n}.pdf", 1, 10) is None  # returns at once
    assert indexer.waiting() == 3
    release.set()
    assert indexer.wait()
    assert most == 1
    assert names == {"deskc-pdf-text"}


def test_a_reader_that_fails_does_not_stop_the_queue(tmp_path: Path) -> None:
    def reader(path: Path) -> PdfText:
        if path.name == "bad.pdf":
            raise RuntimeError("boom")
        return PdfText("indexed", ("fine",), 1)

    indexer = PdfIndexer(folder=lambda: tmp_path / "c", reader=reader)
    indexer.ask(tmp_path / "bad.pdf", 1, 10)
    indexer.ask(tmp_path / "good.pdf", 1, 10)
    assert indexer.wait()
    bad = indexer.ask(tmp_path / "bad.pdf", 1, 10)
    good = indexer.ask(tmp_path / "good.pdf", 1, 10)
    assert bad and bad.state == "broken"
    assert good and good.state == "indexed"


def test_a_search_finds_a_word_inside_a_pdf_with_its_page(
    project: Project, indexer: PdfIndexer
) -> None:
    make_pdf(
        papers(project) / "pump-notes.pdf", ["Intro to flow", "Wear is worse under cavitation"]
    )
    index = SearchIndex(indexer)
    first = index.search(project, "cavitation")
    assert first == []  # still being read: no text yet
    assert index.indexing == 1
    assert indexer.wait()
    [hit] = index.search(project, "cavitation")
    assert index.indexing == 0
    assert (hit.slug, hit.page, hit.state) == ("papers-pump-notes", 2, "")
    assert hit.snippet[slice(*hit.marks[0])] == "cavitation"


def test_a_typo_finds_the_word_inside_a_pdf(project: Project, indexer: PdfIndexer) -> None:
    make_pdf(papers(project) / "pump.pdf", ["x", "the cavitation number"])
    index = SearchIndex(indexer)
    index.search(project, "cavitation")
    assert indexer.wait()
    [hit] = index.search(project, "cavitaton")
    assert hit.page == 2


def test_the_file_name_is_found_while_the_text_is_being_read(
    project: Project, tmp_path: Path
) -> None:
    release = threading.Event()
    slow = PdfIndexer(
        folder=lambda: tmp_path / "c",
        reader=lambda p: (release.wait(5), extract(p))[1],
    )
    make_pdf(papers(project) / "turbine.pdf", ["blade"])
    index = SearchIndex(slow)
    [hit] = index.search(project, "turbine")
    assert (hit.in_title, hit.page, hit.state) == (True, 0, "indexing")
    assert index.indexing == 1
    release.set()
    assert slow.wait()
    [hit] = index.search(project, "blade")
    assert hit.page == 1
    assert index.indexing == 0


def test_a_search_never_waits_for_a_pdf(project: Project, tmp_path: Path) -> None:
    release = threading.Event()
    slow = PdfIndexer(
        folder=lambda: tmp_path / "c", reader=lambda p: (release.wait(5), PdfText("x"))[1]
    )
    make_pdf(papers(project) / "a.pdf", ["words"])
    index = SearchIndex(slow)
    done = threading.Event()
    threading.Thread(target=lambda: (index.search(project, "words"), done.set())).start()
    assert done.wait(2)
    release.set()
    slow.wait()


def test_the_states_of_the_pdfs_are_listed(project: Project, indexer: PdfIndexer) -> None:
    make_pdf(papers(project) / "good.pdf", ["words"])
    make_pdf(papers(project) / "scan.pdf", [""])
    (papers(project) / "broken.pdf").write_bytes(b"%PDF-1.4 junk")
    index = SearchIndex(indexer)
    assert set(index.pdf_states(project).values()) == {"indexing"}
    assert indexer.wait()
    assert index.pdf_states(project) == {
        "papers-good": "indexed",
        "papers-scan": "scanned",
        "papers-broken": "broken",
    }


def test_a_partial_pdf_is_found_and_says_so(project: Project, tmp_path: Path) -> None:
    make_pdf(papers(project) / "long.pdf", ["alpha", "beta", "gamma", "delta"])
    indexer = PdfIndexer(
        folder=lambda: tmp_path / "c", reader=lambda path: extract(path, max_pages=2)
    )
    index = SearchIndex(indexer)
    index.search(project, "alpha")
    assert indexer.wait()
    [hit] = index.search(project, "beta")
    assert (hit.page, hit.state) == (2, "partial")
    assert index.search(project, "gamma") == []


def test_a_changed_pdf_is_searched_again(project: Project, indexer: PdfIndexer) -> None:
    pdf = make_pdf(papers(project) / "a.pdf", ["oldword"])
    index = SearchIndex(indexer)
    index.search(project, "oldword")
    assert indexer.wait()
    assert len(index.search(project, "oldword")) == 1
    at = pdf.stat()
    make_pdf(pdf, ["newword here"])
    os.utime(pdf, ns=(at.st_atime_ns, at.st_mtime_ns + 5_000_000_000))
    index.search(project, "newword")
    assert indexer.wait()
    assert index.search(project, "oldword") == []
    assert len(index.search(project, "newword")) == 1


def test_the_hub_answers_with_the_page_the_state_and_how_many_are_being_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deskc.projects import Registry
    from deskc.server import Boards, make_server

    monkeypatch.setenv("DESKC_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(pdf_text, "_shared_indexer", None)
    root = tmp_path / "repo"
    (root / "papers").mkdir(parents=True)
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "papers"\npath = "papers"\ninclude = "*.pdf"\n'
    )
    make_pdf(root / "papers" / "pump.pdf", ["one", "cavitation here"])
    make_pdf(root / "papers" / "scan.pdf", [""])
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    name = boards.add(root).project.name
    port = server.server_address[1]
    host = f"{name}.localhost:{port}"
    try:
        pdf_text.shared().wait()
        get(port, host, "/api/pdfs").read()  # starts the reading
        assert pdf_text.shared().wait()
        deadline = time.monotonic() + 20
        while True:  # the background thread takes the finished text a moment later
            states = json.loads(get(port, host, "/api/pdfs").read())
            reply = get(port, host, "/api/search?q=cavitation")
            found = json.loads(reply.read())
            if states == {"papers-pump": "indexed", "papers-scan": "scanned"} and found:
                break
            assert time.monotonic() < deadline
            time.sleep(0.05)
        [hit] = found
        assert (hit["slug"], hit["page"]) == ("papers-pump", 2)
        assert reply.headers["X-Deskc-Indexing"] == "0"
    finally:
        server.shutdown()
        server.server_close()
        monkeypatch.setattr(pdf_text, "_shared_indexer", None)
