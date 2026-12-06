"""A page of the running app as an option: allowed addresses, and the warnings from a probe."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from deskc import mcp_server, pages
from deskc.store import Project


class App(BaseHTTPRequestHandler):
    """A stand-in for the app. ``/deny`` forbids framing, ``/csp`` limits it, the rest is fine."""

    def do_GET(self) -> None:
        self.send_response(200)
        if self.path == "/deny":
            self.send_header("X-Frame-Options", "DENY")
        if self.path == "/csp":
            self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(b"<p>app</p>")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@pytest.fixture
def app() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:5173/settings",
        "http://127.0.0.1:3000/",
        "http://[::1]:3000/x?y=1#z",
        "https://crm.localhost:5173/a",
    ],
)
def test_an_address_on_this_computer_is_allowed(url: str) -> None:
    assert pages.check_page_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/",
        "http://192.168.1.5:3000/",
        "http://localhost.evil.com/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://x" + "a" * 2000 + ".localhost/",
    ],
)
def test_any_other_address_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="url"):
        pages.check_page_url(url)


def test_the_hub_port_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESKC_PORT", "8765")
    with pytest.raises(ValueError, match="hub's port"):
        pages.check_page_url("http://crm.localhost:8765/files/x")


def test_a_fine_page_has_no_problem(app: str) -> None:
    assert pages.probe(f"{app}/") == []


def test_a_page_that_forbids_framing_is_reported(app: str) -> None:
    assert "X-Frame-Options" in pages.probe(f"{app}/deny")[0]
    assert "frame-ancestors" in pages.probe(f"{app}/csp")[0]


def test_nothing_listening_is_reported() -> None:
    problems = pages.probe("http://127.0.0.1:9/")
    assert "nothing answers" in problems[0]


def test_a_localhost_app_warns_about_cookies_when_the_board_has_a_name(app: str) -> None:
    problems = pages.probe(f"{app}/", "crm")
    assert len(problems) == 1
    assert "crm.localhost" in problems[0]


def test_a_url_option_has_a_url_and_no_file(tmp_path: Path) -> None:
    project = Project("p", tmp_path)
    project.propose_url_option("settings", "a", "http://localhost:5173/s", "n", view="web:/s")
    option = project.load_designs()[0].options[0]
    assert (option.url, option.file, option.story) == ("http://localhost:5173/s", "", None)
    with pytest.raises(ValueError, match="no HTML"):
        project.patch_option("settings", "a", "x", "y")


def test_the_tool_lists_warnings_after_the_result(tmp_path: Path, app: str) -> None:
    mcp_server.configure(tmp_path)
    text = mcp_server.propose_url_option("s", "a", f"{app}/deny", "n", view="web:/s")
    first, *warnings = text.splitlines()
    assert first.startswith("wrote option a of design s (page ")
    assert any("X-Frame-Options" in w for w in warnings)
