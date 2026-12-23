"""The hub serves a page of an agent only to the frame inside its wrapper (22-12-2026 issue)."""

from __future__ import annotations

import re
import threading
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from deskc.export import page_url
from deskc.projects import Registry
from deskc.server import Boards, make_server
from deskc.wrapper import hub_token


@pytest.fixture
def get(tmp_path: Path) -> Iterator[Callable[..., tuple[str, str]]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tmp_path / "repo"
    (root / "product" / "docs").mkdir(parents=True)
    (root / "product" / "docs" / "one.md").write_text("# One\n\nwords\n")
    name = boards.add(root).project.name
    port = server.server_address[1]

    def fetch(path: str, dest: str | None = None) -> tuple[str, str]:
        headers = {"Host": f"{name}.localhost:{port}"}
        if dest:
            headers["Sec-Fetch-Dest"] = dest
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
        with urllib.request.urlopen(request) as response:  # noqa: S310 (the test hub, http)
            return response.read().decode(), str(response.headers["Content-Security-Policy"])

    yield fetch
    server.shutdown()
    server.server_close()


def test_a_top_level_visit_gets_the_wrapper(get: Callable[..., tuple[str, str]]) -> None:
    page, policy = get("/docs/one.html", "document")
    assert 'id="page"' in page
    assert "frame-src http://repo.localhost:" in policy
    assert "words" not in page


def test_a_frame_without_the_marker_gets_the_wrapper(get: Callable[..., tuple[str, str]]) -> None:
    page, _policy = get("/docs/one.html?v=1", "iframe")
    assert 'id="page"' in page


def test_the_frame_in_the_wrapper_gets_the_page(get: Callable[..., tuple[str, str]]) -> None:
    wrapper, _policy = get("/docs/one.html?v=1", "document")
    src = re.search(r'src="([^"]+)"', wrapper)
    assert src is not None
    page, policy = get(src.group(1).replace("&amp;", "&"), "iframe")
    assert "words" in page
    assert "frame-src 'none'" in policy


def test_the_browser_that_makes_the_pdf_gets_the_page(get: Callable[..., tuple[str, str]]) -> None:
    url = page_url("http://repo.localhost:1", "one", paper="a4")
    page, _policy = get(url.split(":1", 1)[1], "document")
    assert "words" in page


def test_export_without_the_hub_token_gets_the_wrapper(get: Callable[..., tuple[str, str]]) -> None:
    for dest in ("document", None):
        page, _policy = get("/docs/one.html?print=1&export=1&paper=a4", dest)
        assert 'id="page"' in page
        assert "words" not in page
    wrong = "/docs/one.html?print=1&export=1&paper=a4&ht=" + "0" * 32
    assert 'id="page"' in get(wrong, "document")[0]


def test_the_token_of_one_page_does_not_open_another(get: Callable[..., tuple[str, str]]) -> None:
    other = f"/docs/two.html?export=1&ht={hub_token('/docs/one.html')}"
    assert 'id="page"' in get(other, "document")[0]


def test_the_marker_of_old_versions_does_not_give_the_page(
    get: Callable[..., tuple[str, str]],
) -> None:
    for dest in ("iframe", "document", None):
        page, _policy = get("/docs/one.html?inner=1", dest)
        assert 'id="page"' in page
        assert "words" not in page


def test_only_the_board_may_frame_the_wrapper(get: Callable[..., tuple[str, str]]) -> None:
    _page, policy = get("/docs/one.html", "iframe")
    assert policy.endswith("frame-ancestors http://repo.localhost:" + policy.rsplit(":", 1)[1])


def test_the_board_page_cannot_be_framed(get: Callable[..., tuple[str, str]]) -> None:
    _page, policy = get("/")
    assert "frame-ancestors 'none'" in policy
