"""A cloned repository cannot make the board unsafe or break it (23-12-2026 issue)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from conftest import granted
from deskc.pages import check_page_url
from deskc.projects import Registry
from deskc.server import Boards, make_server
from deskc.store import Project, load_design

Reply = tuple[int, bytes, dict[str, str]]

DESIGN = """view: Home
title: {title}
chosen: null
options:
- id: a
  url: {url}
  note: n
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "repo"
    (folder / "product" / "docs" / "assets" / "d").mkdir(parents=True)
    (folder / "product" / "designs").mkdir(parents=True)
    return folder


@pytest.fixture
def get(tmp_path: Path, root: Path) -> Iterator[Callable[..., Reply]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, lambda _url: None)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    name = boards.add(root).project.name
    port = server.server_address[1]

    def fetch(path: str, headers: dict[str, str] | None = None) -> Reply:
        sent = {"Host": f"{name}.localhost:{port}", **(headers or {})}
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=sent)
        try:
            with urllib.request.urlopen(request) as response:  # noqa: S310 (the test hub, http)
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    yield fetch
    server.shutdown()
    server.server_close()


def write_design(root: Path, name: str, text: str) -> Path:
    path = root / "product" / "designs" / f"{name}.yaml"
    path.write_text(text)
    return path


def test_an_option_url_that_fails_the_check_has_no_url_and_shows_the_error(root: Path) -> None:
    path = write_design(root, "d", DESIGN.format(title="D", url="https://evil.example/x"))
    (option,) = load_design(path).options
    assert option.url is None
    assert option.error is not None
    assert "this computer" in option.error


def test_an_option_url_on_the_hub_port_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESKC_PORT", "18999")
    path = write_design(root, "d", DESIGN.format(title="D", url="http://localhost:18999/"))
    (option,) = load_design(path).options
    assert option.url is None
    assert "hub's port" in (option.error or "")


def test_an_option_url_on_this_computer_is_kept(root: Path) -> None:
    url = "http://127.0.0.1:9999/page"
    path = write_design(root, "d", DESIGN.format(title="D", url=url))
    (option,) = load_design(path).options
    assert (option.url, option.error) == (check_page_url(url), None)


def test_the_board_lists_a_bad_url_with_its_error(root: Path, get: Callable[..., Reply]) -> None:
    write_design(root, "d", DESIGN.format(title="D", url="https://evil.example/x"))
    status, body, _headers = get("/api/board")
    option = json.loads(body)["designs"][0]["options"][0]
    assert status == 200
    assert option["url"] is None
    assert option["error"]


def test_a_design_without_view_is_listed_as_a_problem_and_the_board_loads(
    root: Path, get: Callable[..., Reply]
) -> None:
    write_design(root, "noview", "title: no view\noptions: []\n")
    write_design(root, "good", DESIGN.format(title="Good", url="http://127.0.0.1:9999/"))
    status, body, _headers = get("/api/board")
    board = json.loads(body)
    assert status == 200
    assert [d["slug"] for d in board["designs"]] == ["good"]
    assert [p["file"] for p in board["problems"]] == ["designs/noview.yaml"]
    assert "view" in board["problems"][0]["error"]


@pytest.mark.parametrize(
    "text",
    ["view: 5\noptions: []\n", "- a\n- b\n", "view: x\noptions: [1]\n", "view: [\n", "view: x\n"],
)
def test_a_bad_design_file_raises_a_value_error(root: Path, text: str) -> None:
    with pytest.raises(ValueError, match=r"design|view"):
        load_design(write_design(root, "bad", text))


def test_the_project_keeps_listing_after_one_bad_design(root: Path) -> None:
    write_design(root, "bad", "view: [\n")
    write_design(root, "good", DESIGN.format(title="Good", url="http://127.0.0.1:9999/"))
    project = Project("test", root)
    assert [d.slug for d in project.load_designs()] == ["good"]
    assert [p.file for p in project.design_problems()] == ["designs/bad.yaml"]


def test_a_document_that_names_the_pdf_viewer_gets_no_connect_rule(
    root: Path, get: Callable[..., Reply]
) -> None:
    (root / "product" / "docs" / "talk.md").write_text("# Talk\n\nsee /vendor/pdfjs-6.5.438 here\n")
    _status, _body, headers = get(granted("/docs/talk.html"))
    assert "connect-src 'none'" in headers["Content-Security-Policy"]


def test_a_linked_document_is_not_served_or_listed(
    tmp_path: Path, root: Path, get: Callable[..., Reply]
) -> None:
    secret = tmp_path / "secret.html"
    secret.write_text("<p>SECRET</p>")
    (root / "product" / "docs" / "sym.html").symlink_to(secret)
    status, body, _headers = get(granted("/docs/sym.html"))
    assert status == 404
    assert b"SECRET" not in body
    assert Project("test", root).load_documents() == []


def test_a_linked_picture_is_not_served(
    tmp_path: Path, root: Path, get: Callable[..., Reply]
) -> None:
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"\x89PNG secret")
    folder = root / "product" / "docs" / "assets" / "d"
    (folder / "s.png").symlink_to(secret)
    (folder / "r.png").write_bytes(b"\x89PNG plain")
    assert get("/docs/assets/d/s.png")[0] == 404
    assert get("/docs/assets/d/r.png")[0] == 200


def test_a_linked_assets_folder_is_not_served(
    tmp_path: Path, root: Path, get: Callable[..., Reply]
) -> None:
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "d").mkdir(parents=True)
    (elsewhere / "d" / "r.png").write_bytes(b"\x89PNG plain")
    plain = root / "product" / "docs" / "assets"
    (plain / "d").rmdir()
    plain.rmdir()
    plain.symlink_to(elsewhere, target_is_directory=True)
    assert get("/docs/assets/d/r.png")[0] == 404


def test_the_api_is_not_sniffed_and_not_embedded_by_another_site(
    root: Path, get: Callable[..., Reply]
) -> None:
    for path in ("/api/board", "/api/ping", "/api/notes"):
        _status, _body, headers = get(path)
        assert headers["X-Content-Type-Options"] == "nosniff", path
        assert headers["Cross-Origin-Resource-Policy"] == "same-origin", path
    # the hub's own pages keep their other headers
    assert "Cross-Origin-Resource-Policy" not in get("/")[2]


def test_the_board_page_has_a_policy_that_frames_only_this_computer(
    get: Callable[..., Reply],
) -> None:
    _status, _body, headers = get("/")
    rules = dict(p.strip().split(" ", 1) for p in headers["Content-Security-Policy"].split(";"))
    assert rules["frame-ancestors"] == "'none'"
    assert rules["connect-src"] == "'self'"
    assert rules["default-src"] == "'none'"
    assert "unsafe-eval" not in rules["script-src"]
    assert "*" not in rules["script-src"].split()
    assert "http:" not in rules["frame-src"].split()
    assert "https://evil.example" not in rules["frame-src"]
