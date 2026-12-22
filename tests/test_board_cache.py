"""The board list is answered from a tag: an unchanged board costs a 304 with no body."""

import http.client
import json
import os
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc.projects import Registry
from deskc.server import Boards, Handler, make_server
from test_server import Client, register

CONFIG = '[[space]]\nname = "notes"\npath = "notes"\n'


@pytest.fixture(autouse=True)
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "hubstate"
    folder.mkdir()
    monkeypatch.setenv("DESKC_STATE", str(folder))


@pytest.fixture
def hub_client(tmp_path: Path) -> Iterator[tuple[Client, Path]]:
    server = make_server(0, Boards(Registry(tmp_path / "projects.json")))
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tmp_path / "shop"
    (folder / "notes").mkdir(parents=True)
    (folder / "deskc.toml").write_text(CONFIG)
    (folder / "notes" / "a.md").write_text("# A\n\nfirst\n")
    (folder / "notes" / "b.md").write_text("# B\n\nsecond\n")
    yield Client(server.server_address[1]), folder
    server.shutdown()
    server.server_close()


def board(client: Client, host: str, tag: str | None = None) -> tuple[int, bytes, str | None]:
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    headers = {"Host": host, **({"If-None-Match": tag} if tag else {})}
    connection.request("GET", "/api/board", headers=headers)
    reply = connection.getresponse()
    body = reply.read()
    etag = reply.getheader("ETag")
    connection.close()
    return reply.status, body, etag


def settle(folder: Path) -> None:
    """Age the files, so the scan is allowed to keep its answer."""
    for p in [folder, *folder.rglob("*")]:
        os.utime(p, (1_000_000_000, 1_000_000_000))


def slugs(body: bytes) -> list[str]:
    return sorted(d["slug"] for d in json.loads(body)["docs"])


def test_an_unchanged_board_answers_304_with_no_body(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    settle(folder)
    status, body, tag = board(client, host)
    assert status == 200
    assert tag
    assert len(slugs(body)) == 2
    status, body, again = board(client, host, tag)
    assert (status, body, again) == (304, b"", tag)


def test_a_new_edited_and_deleted_file_changes_the_tag(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    settle(folder)
    _, _, tag = board(client, host)
    (folder / "notes" / "c.md").write_text("# C\n\nthird\n")
    status, body, added = board(client, host, tag)
    assert status == 200
    assert added != tag
    assert len(slugs(body)) == 3
    settle(folder)
    _, _, tag = board(client, host)
    (folder / "notes" / "a.md").write_text("# A changed\n\nfirst\n")
    status, body, edited = board(client, host, tag)
    assert status == 200
    assert edited != tag
    assert "A changed" in body.decode()
    settle(folder)
    _, _, tag = board(client, host)
    (folder / "notes" / "b.md").unlink()
    status, body, _ = board(client, host, tag)
    assert status == 200
    assert len(slugs(body)) == 2


class Gone:
    """A socket file the browser has closed."""

    def write(self, data: bytes) -> None:
        raise BrokenPipeError

    def flush(self) -> None:
        raise ConnectionResetError


def test_a_browser_that_left_is_not_an_error() -> None:
    handler = object.__new__(Handler)
    handler.wfile = Gone()  # pyright: ignore[reportAttributeAccessIssue]
    handler.request_version = "HTTP/1.1"
    handler.requestline = "GET /docs/x.html HTTP/1.1"
    handler.command = "GET"
    handler.path = "/docs/x.html"
    handler.client_address = ("127.0.0.1", 1)
    handler.close_connection = False
    handler.send_body(200, b"<p>page</p>", "text/html")
    assert handler.close_connection is True
