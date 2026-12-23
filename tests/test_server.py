"""The hub serves each project by its host name, sends live updates, and refuses foreign callers."""

import http.client
import json
import os
import re
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest

from conftest import granted
from deskc import hub as hub_module
from deskc import server as server_module
from deskc import spaces
from deskc.events import config_path
from deskc.export import find_browser
from deskc.formulas import KATEX_URL
from deskc.pdf import pdf_token
from deskc.projects import Registry
from deskc.render import MERMAID_URL
from deskc.search import SearchIndex
from deskc.server import (
    Boards,
    Feed,
    HubServer,
    ProjectBoard,
    agent_message,
    make_server,
    open_browser,
    origin_ok,
    parse_host,
    publish_file_changes,
    watch_files,
)
from deskc.store import Project

PAGE = "<!doctype html><p>hello</p>"


def test_feed_sends_each_message_to_every_subscriber() -> None:
    feed = Feed()
    first, second = feed.subscribe(), feed.subscribe()
    feed.publish({"type": "file", "path": "designs/home.yaml"})
    assert (
        first.get_nowait() == second.get_nowait() == {"type": "file", "path": "designs/home.yaml"}
    )


def drain(subscriber: Any) -> list[dict[str, Any]]:
    """Every message waiting for ``subscriber``."""
    out: list[dict[str, Any]] = []
    while not subscriber.empty():
        out.append(subscriber.get_nowait())
    return out


def touch(path: Path, mtime: float) -> None:
    """Set the modification time, so the test does not depend on the clock's resolution."""
    os.utime(path, (mtime, mtime))


def test_a_changed_file_is_seen_by_the_watcher(tmp_path: Path) -> None:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    folder = tmp_path / "shop"
    (folder / "product").mkdir(parents=True)
    board = boards.add(folder)
    board.project.write_document("kept", "# Kept\n\ntext")
    board.project.write_document("edited", "# Edited\n\ntext")
    board.project.write_document("gone", "# Gone\n\ntext")
    docs = board.project.docs
    for path in docs.iterdir():
        touch(path, 1_000_000)
    page = board.feed.subscribe()

    publish_file_changes(board)  # the first pass only takes the snapshot
    assert drain(page) == []

    board.project.write_document("added", "# Added\n\ntext")
    touch(next(docs.glob("edited*")), 2_000_000)
    next(docs.glob("gone*")).unlink()
    publish_file_changes(board)

    messages = drain(page)
    assert [m["type"] for m in messages] == ["files"]
    sent = [(Path(c["path"]).stem, c["what"]) for c in messages[0]["changes"]]
    assert sorted(sent) == [("added", "added"), ("edited", "changed"), ("gone", "removed")]

    publish_file_changes(board)  # nothing changed since
    assert drain(page) == []


def test_the_watcher_sends_nothing_while_no_page_is_open(tmp_path: Path) -> None:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    folder = tmp_path / "shop"
    (folder / "product").mkdir(parents=True)
    board = boards.add(folder)
    board.project.write_document("brief", "# Brief\n\ntext")
    page = board.feed.subscribe()
    publish_file_changes(board)
    assert board.seen is not None
    board.feed.unsubscribe(page)

    board.project.write_document("late", "# Late\n\ntext")
    publish_file_changes(board)
    assert board.seen is None  # the next page that opens starts from a new snapshot


def test_feed_stops_sending_to_a_page_that_left() -> None:
    feed = Feed()
    gone = feed.subscribe()
    feed.unsubscribe(gone)
    feed.publish({"type": "file", "path": "x"})
    assert gone.empty()


def test_a_page_that_opens_later_sees_where_the_agent_is() -> None:
    feed = Feed()
    seen = feed.subscribe()
    feed.set_agent(
        agent_message({"id": "a1", "name": "Claude", "color": "#d9772b", "action": "reading"})
    )
    assert seen.get_nowait()["action"] == "reading"
    (known,) = feed.agents_now()
    assert known["name"] == "Claude"
    assert known["age"] >= 0


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"id": "a", "name": "n", "color": "c"},
        {"id": "a", "name": "n", "color": "c", "action": 1},
    ],
)
def test_an_agent_message_needs_text_fields(body: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="non-empty strings"):
        agent_message(body)


def test_an_agent_message_cuts_long_text() -> None:
    long = "x" * 500
    message = agent_message({"id": "a", "name": "n", "color": "c", "action": long, "target": "d/a"})
    assert len(message["action"]) == 80
    assert message["target"] == "d/a"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("localhost:8765", (True, None)),
        ("127.0.0.1:8765", (True, None)),
        ("[::1]:8765", (True, None)),
        ("cabildo.localhost:8765", (True, "cabildo")),
        ("Cabildo.LOCALHOST", (True, "cabildo")),
        ("evil.com", (False, None)),
        ("evil.com:8765", (False, None)),
        ("a.b.localhost:8765", (False, None)),
        ("localhost.evil.com", (False, None)),
        (None, (False, None)),
        ("", (False, None)),
    ],
)
def test_parse_host(header: str | None, expected: tuple[bool, str | None]) -> None:
    assert parse_host(header) == expected


def test_a_post_needs_no_origin_or_its_own() -> None:
    assert origin_ok(None, "x.localhost:1")
    assert origin_ok("http://x.localhost:1", "x.localhost:1")
    assert not origin_ok("http://evil.com", "x.localhost:1")
    assert not origin_ok("null", "x.localhost:1")
    assert not origin_ok("http://y.localhost:1", "x.localhost:1")


class Client:
    """Call a running hub with any ``Host`` and ``Origin``."""

    def __init__(self, port: int) -> None:
        self.port = port

    def call(  # noqa: PLR0913 (a method, a path, a host and what a test changes)
        self,
        method: str,
        path: str,
        host: str,
        body: dict[str, Any] | None = None,
        origin: str | None = None,
        *,
        board: bool = False,
    ) -> tuple[int, Any]:
        headers = {"Host": host}
        if board:
            headers["X-Deskc-Board"] = "1"
        if origin is not None:
            headers["Origin"] = origin
        payload = json.dumps(body) if body is not None else None
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request(method, granted(path), payload, headers)
        reply = connection.getresponse()
        raw = reply.read()
        connection.close()
        try:
            return reply.status, json.loads(raw)
        except ValueError:
            return reply.status, raw.decode()


@pytest.fixture
def hub_client(tmp_path: Path) -> Iterator[tuple[Client, Path]]:
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server: HubServer | None = make_server(0, boards)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tmp_path / "shop"
    (folder / "product").mkdir(parents=True)
    yield Client(server.server_address[1]), folder
    server.shutdown()
    server.server_close()


def register(client: Client, folder: Path) -> str:
    status, data = client.call("POST", "/api/projects", "localhost", {"root": str(folder)})
    assert status == 200
    return str(data["name"])


def test_the_home_page_lists_registered_projects(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    assert register(client, folder) == "shop"
    status, page = client.call("GET", "/", "localhost")
    assert status == 200
    assert f"shop.localhost:{client.port}" in page


def test_a_project_is_served_on_its_own_host(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    host = f"shop.localhost:{client.port}"
    assert client.call("GET", "/api/designs", host) == (200, [])
    status, ping = client.call("GET", "/api/ping", host)
    assert (status, ping["project"], ping["root"]) == (200, "shop", str(folder))
    assert client.call("GET", "/api/ping", f"nope.localhost:{client.port}")[0] == 404


def test_a_foreign_host_is_refused(hub_client: tuple[Client, Path]) -> None:
    client, _ = hub_client
    assert client.call("GET", "/", "evil.com")[0] == 421
    assert client.call("GET", "/api/ping", "evil.com:8765")[0] == 421


def test_a_foreign_origin_cannot_change_a_board(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).propose_option("home", "a", PAGE, "first", view="web:/")
    host = f"shop.localhost:{client.port}"
    choose = {"design": "home", "option": "a"}
    for origin in ("http://evil.com", "null", f"http://other.localhost:{client.port}"):
        assert client.call("POST", "/api/choose", host, choose, origin)[0] == 403
    assert Project("shop", folder).load_designs()[0].chosen is None
    assert client.call("POST", "/api/choose", host, choose, f"http://{host}")[0] == 200
    assert Project("shop", folder).load_designs()[0].chosen == "a"


def test_a_file_outside_the_designs_folder_is_not_served(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    (folder / "secret.txt").write_text("secret")
    host = f"shop.localhost:{client.port}"
    assert client.call("GET", "/files/../../secret.txt", host)[0] == 404


def test_a_root_must_be_an_existing_absolute_folder(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    assert client.call("POST", "/api/projects", "localhost", {"root": "relative"})[0] == 400
    assert client.call("POST", "/api/projects", "localhost", {"root": str(folder / "no")})[0] == 400


def test_an_agent_update_reaches_the_feed_of_that_project(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    host = f"shop.localhost:{client.port}"
    message = {"id": "a", "name": "Claude", "color": "#000", "action": "x", "target": None}
    assert client.call("POST", "/api/agent", host, message)[0] == 200
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", "/events", headers={"Host": host})
    reply = connection.getresponse()
    assert reply.status == 200
    assert '"type": "hello"' in reply.fp.readline().decode()  # pyright: ignore[reportOptionalMemberAccess]
    reply.fp.readline()  # blank separator between SSE messages  # pyright: ignore[reportOptionalMemberAccess]
    assert '"type": "agent"' in reply.fp.readline().decode()  # pyright: ignore[reportOptionalMemberAccess]
    connection.close()


def test_option_and_document_pages_carry_the_page_bridge(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    project.write_document("brief", "# Brief\n\ntext")
    host = f"shop.localhost:{client.port}"
    for path in ("/files/home/a.html", "/docs/brief.html"):
        status, page = client.call("GET", path, host)
        assert status == 200
        assert 'deskc: "ready"' in page


def test_the_shared_stylesheet_is_served_as_css_without_the_bridge(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).write_design_css("home", "body { color: red }")
    host = f"shop.localhost:{client.port}"
    status, css = client.call("GET", "/files/home/shared.css", host)
    assert (status, css) == (200, "body { color: red }")
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", "/files/home/shared.css", headers={"Host": host})
    assert connection.getresponse().getheader("Content-Type").startswith("text/css")  # pyright: ignore[reportOptionalMemberAccess]
    connection.close()


def test_a_person_leaves_a_note_through_the_page(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).propose_option("home", "a", PAGE, "first", view="web:/")
    host = f"shop.localhost:{client.port}"
    note = {"target": "home/a", "kind": "changes", "text": "bigger buttons"}
    assert client.call("POST", "/api/note", host, note)[0] == 200
    assert client.call("POST", "/api/note", host, {**note, "text": " "})[0] == 400
    assert client.call("POST", "/api/note", host, {**note, "kind": "handled"})[0] == 400
    assert client.call("POST", "/api/note", host, {**note, "target": "nope/x"})[0] == 400
    assert client.call("POST", "/api/note", host, note, "http://evil.com")[0] == 403
    status, listing = client.call("GET", "/api/notes", host)
    assert status == 200
    assert [(n["author"], n["kind"], n["text"]) for n in listing] == [
        ("person", "changes", "bigger buttons")
    ]


def test_a_note_with_a_pin_comes_through_the_page(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).propose_option("home", "a", PAGE, "first", view="web:/")
    host = f"shop.localhost:{client.port}"
    pin = {"space": "frame", "x": 0.5, "y": 0.5, "width": 800, "height": 600}
    note = {"target": "home/a", "kind": "note", "text": "this", "pin": pin}
    assert client.call("POST", "/api/note", host, note)[0] == 200
    assert client.call("POST", "/api/note", host, {**note, "pin": "here"})[0] == 400
    assert client.call("POST", "/api/note", host, {**note, "pin": None})[0] == 200
    listing = client.call("GET", "/api/notes", host)[1]
    assert [n["pin"] and n["pin"]["x"] for n in listing] == [0.5, None]


def test_a_note_and_a_choice_run_the_on_event_command(
    hub_client: tuple[Client, Path], tmp_path: Path
) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).propose_option("home", "a", PAGE, "first", view="web:/")
    seen = tmp_path / "seen"
    append = "import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '\\n')"
    config_path().parent.mkdir(parents=True)
    config_path().write_text(json.dumps({"on_event": [sys.executable, "-c", append, str(seen)]}))
    host = f"shop.localhost:{client.port}"
    client.call("POST", "/api/note", host, {"target": "home/a", "kind": "note", "text": "hi"})
    client.call("POST", "/api/choose", host, {"design": "home", "option": "a"})
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if seen.exists() and len(seen.read_text().splitlines()) == 2:
            break
        time.sleep(0.05)
    assert [json.loads(line)["kind"] for line in seen.read_text().splitlines()] == [
        "note",
        "choice",
    ]


def test_a_screenshot_is_taken_only_from_a_page_of_the_board(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    host = f"shop.localhost:{client.port}"
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20

    def send(body: bytes, origin: str | None, length: int | None = None) -> tuple[int, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
        headers = {"Host": host, "Content-Length": str(len(body) if length is None else length)}
        if origin:
            headers["Origin"] = origin
        connection.request("POST", "/api/shot?w=4&h=3&x=1&y=2", body=body, headers=headers)
        reply = connection.getresponse()
        result = reply.status, reply.read()
        connection.close()
        return result

    assert send(png, None)[0] == 403
    assert send(png, "http://evil.com")[0] == 403
    assert send(b"", f"http://{host}", length=11 * 1024 * 1024)[0] == 413
    assert send(b"<svg/>", f"http://{host}")[0] == 400
    assert project.load_shots() == []
    assert send(png, f"http://{host}")[0] == 200
    (shot,) = project.load_shots()
    assert (shot.width, shot.height, shot.x, shot.y) == (4, 3, 1, 2)

    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", f"/shots/{shot.file}", headers={"Host": host})
    reply = connection.getresponse()
    assert reply.read() == png
    assert reply.getheader("Content-Type") == "image/png"
    assert reply.getheader("X-Content-Type-Options") == "nosniff"
    assert reply.getheader("Cross-Origin-Resource-Policy") == "same-origin"
    connection.close()
    assert client.call("GET", f"/shots/{shot.id}.yaml", host)[0] == 404
    assert client.call("GET", "/shots/..%2Fnotes.jsonl", host)[0] == 404

    move = {"kind": "shot", "id": shot.id, "x": 9, "y": 8}
    assert client.call("POST", "/api/move", host, move)[0] == 200
    assert client.call("GET", "/api/shots", host)[1][0]["x"] == 9
    assert client.call("POST", "/api/shot/delete", host, {"id": shot.id})[0] == 200
    assert client.call("GET", "/api/shots", host)[1] == []


def test_the_search_answers_with_documents_and_marks(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    Project("shop", folder).write_document("plan", "# Plan\n\nThe budget is small.")
    status, found = 0, cast("list[dict[str, Any]]", [])
    for _ in range(400):  # the background thread builds the index; a request never waits for it
        status, found = client.call("GET", "/api/search?q=budget", host)
        if found:
            break
        time.sleep(0.05)
    assert status == 200
    assert [(h["slug"], h["snippet"]) for h in found] == [("plan", "Plan The budget is small.")]
    assert found[0]["marks"] == [[9, 15]]
    assert client.call("GET", "/api/search?q=x", host)[1] == []
    assert client.call("GET", "/api/search", host)[1] == []


def test_a_document_has_no_place_on_the_canvas_to_save(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    move = {"kind": "doc", "slug": "plan", "x": 1, "y": 2}
    assert client.call("POST", "/api/move", host, move)[0] == 400


def test_a_post_larger_than_its_limit_is_refused(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    headers = {"Host": f"shop.localhost:{client.port}", "Content-Length": str(2 * 1024 * 1024)}
    connection.request("POST", "/api/note", body=b"", headers=headers)
    assert connection.getresponse().status == 413
    connection.close()


def test_agent_pages_cannot_act_as_the_board(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    project.propose_option("home", "a", PAGE, "first", view="web:/")
    project.write_document("hours", "<h1>T</h1><script>1</script>", as_html=True)
    host = f"shop.localhost:{client.port}"
    for path in ("/files/home/a.html", "/docs/hours.html"):
        connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
        connection.request("GET", granted(path), headers={"Host": host})
        reply = connection.getresponse()
        policy = str(reply.getheader("Content-Security-Policy"))
        assert policy.startswith("sandbox allow-scripts; default-src 'none'")
        connection.close()
    note = {"target": "doc/hours", "kind": "note", "text": "hi"}
    assert client.call("POST", "/api/note", host, note, "null")[0] == 403


def test_a_changed_document_carries_the_version_last_read(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    project.write_document("brief", "# Brief\n\nfirst </script>")
    project.write_document("brief", "# Brief\n\nsecond")
    host = f"shop.localhost:{client.port}"
    page = client.call("GET", "/docs/brief.html", host)[1]
    assert "window.deskcChanges = " in page
    assert "first" in page
    assert "\\u003cp>" in page
    assert client.call("POST", "/api/doc/read", host, {"slug": "brief"})[0] == 200
    assert "window.deskcChanges = " not in client.call("GET", "/docs/brief.html", host)[1]
    assert client.call("POST", "/api/doc/read", host, {"slug": "../x"})[0] == 400


def test_only_the_print_page_may_open_the_print_dialog(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    project.write_document("brief", "# Brief")
    host = f"shop.localhost:{client.port}"
    for path, allowed in (("/docs/brief.html", False), ("/docs/brief.html?print=1", True)):
        connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
        connection.request("GET", granted(path), headers={"Host": host})
        reply = connection.getresponse()
        policy = str(reply.getheader("Content-Security-Policy"))
        assert ("allow-modals" in policy) is allowed
        assert (b"print()" in reply.read()) is allowed
        assert "allow-same-origin" not in policy
        connection.close()
    assert client.call("POST", "/api/doc/delete", host, {"slug": "brief"})[0] == 200
    assert project.load_documents() == []


def test_a_documents_picture_is_served(hub_client: tuple[Client, Path], tmp_path: Path) -> None:
    client, folder = hub_client
    register(client, folder)
    source = tmp_path / "chart.png"
    source.write_bytes(b"\x89PNG\r\n\x1a\nx")
    Project("shop", folder).add_image("brief", source)
    host = f"shop.localhost:{client.port}"
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", "/docs/assets/brief/chart.png", headers={"Host": host})
    reply = connection.getresponse()
    assert (reply.status, reply.getheader("Content-Type")) == (200, "image/png")
    assert reply.read() == source.read_bytes()
    connection.close()
    for path in ("/docs/assets/brief/..%2F..%2Fnotes.png", "/docs/assets/../../x.png"):
        assert client.call("GET", path, host)[0] == 404


def test_the_catalog_address_reaches_the_page(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    name = register(client, folder)
    host = f"{name}.localhost"
    assert client.call("GET", "/api/catalog", host) == (200, {"url": None})
    settings = folder / "product" / "deskc.yaml"
    settings.write_text("catalog:\n  url: http://localhost:6006/\n")
    assert client.call("GET", "/api/catalog", host) == (200, {"url": "http://localhost:6006"})
    settings.write_text("catalog:\n  url: https://example.com\n")
    status, data = client.call("GET", "/api/catalog", host)
    assert status == 200
    assert data["url"] is None
    assert "catalog url" in data["error"]


@pytest.fixture
def opening_hub(tmp_path: Path) -> Iterator[tuple[Client, Boards, Path, list[str]]]:
    """A hub whose browser opener records the addresses instead of opening a browser."""
    opened: list[str] = []
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    server = make_server(0, boards, opened.append)
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tmp_path / "shop"
    (folder / "product").mkdir(parents=True)
    yield Client(server.server_address[1]), boards, folder, opened
    server.shutdown()
    server.server_close()


def agent_post(client: Client, name: str, **extra: object) -> None:
    body = {"id": "a1", "name": "Claude", "color": "#d9772b", "action": "proposed", **extra}
    assert client.call("POST", "/api/agent", f"{name}.localhost", body)[0] == 200


def wait_for(opened: list[str], count: int) -> None:
    for _ in range(100):
        if len(opened) >= count:
            return
        time.sleep(0.02)


def test_a_proposal_opens_the_board_when_no_page_is_open(
    opening_hub: tuple[Client, Boards, Path, list[str]],
) -> None:
    client, _, folder, opened = opening_hub
    name = register(client, folder)
    agent_post(client, name, target="home/a", attention=True)
    wait_for(opened, 1)
    assert opened == [f"http://{name}.localhost:{client.port}/#home/a"]


def test_the_board_is_not_opened_again_within_the_cooldown(
    opening_hub: tuple[Client, Boards, Path, list[str]],
) -> None:
    client, _, folder, opened = opening_hub
    name = register(client, folder)
    agent_post(client, name, target="home/a", attention=True)
    agent_post(client, name, target="home/b", attention=True)
    wait_for(opened, 1)
    time.sleep(0.1)
    assert len(opened) == 1


def test_the_board_is_not_opened_when_a_page_is_already_open(
    opening_hub: tuple[Client, Boards, Path, list[str]],
) -> None:
    client, boards, folder, opened = opening_hub
    name = register(client, folder)
    board = boards.get(name)
    assert board is not None
    board.feed.subscribe()
    agent_post(client, name, target="home/a", attention=True)
    time.sleep(0.1)
    assert opened == []


def test_a_message_without_attention_does_not_open_the_board(
    opening_hub: tuple[Client, Boards, Path, list[str]],
) -> None:
    client, _, folder, opened = opening_hub
    name = register(client, folder)
    agent_post(client, name, target="home/a")
    agent_post(client, name, target=None, attention=False)
    time.sleep(0.1)
    assert opened == []


def test_the_browser_is_not_opened_when_the_person_turned_it_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(webbrowser, "open", calls.append)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setenv("DESKC_NO_OPEN", "1")
    open_browser("http://x.localhost:8765/")
    monkeypatch.delenv("DESKC_NO_OPEN")
    open_browser("http://x.localhost:8765/")
    assert calls == ["http://x.localhost:8765/"]


def test_the_browser_is_not_opened_over_ssh(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(webbrowser, "open", calls.append)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("SSH_CONNECTION", "1.2.3.4 5 6.7.8.9 22")
    monkeypatch.delenv("DESKC_NO_OPEN", raising=False)
    open_browser("http://x.localhost:8765/")
    assert calls == []


def test_the_shipped_mermaid_is_served(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    status, text = client.call("GET", MERMAID_URL, "shop.localhost")
    assert status == 200
    assert "mermaid" in text


def test_katex_files_are_served_and_fonts_may_be_read_by_a_page_with_no_origin(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    host = "shop.localhost"
    for name, kind in (
        ("katex.min.js", "text/javascript"),
        ("katex.min.css", "text/css"),
        ("fonts/KaTeX_Main-Regular.woff2", "font/woff2"),
    ):
        connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
        connection.request("GET", f"{KATEX_URL}/{name}", headers={"Host": host})
        reply = connection.getresponse()
        assert reply.status == 200
        assert (reply.getheader("Content-Type") or "").startswith(kind)
        assert reply.getheader("Access-Control-Allow-Origin") == "*"
        assert reply.read()
        connection.close()
    assert client.call("GET", f"{KATEX_URL}/../../index.html", host)[0] != 200


def test_the_fonts_are_served_to_a_page_with_no_origin(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    for name, kind in (("fonts.css", "text/css"), ("inter-v20-wght.woff2", "font/woff2")):
        connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
        connection.request("GET", f"/vendor/fonts/{name}", headers={"Host": "shop.localhost"})
        reply = connection.getresponse()
        assert reply.status == 200
        assert (reply.getheader("Content-Type") or "").startswith(kind)
        assert reply.getheader("Access-Control-Allow-Origin") == "*"
        assert reply.read()
        connection.close()


def test_a_report_needs_the_boards_origin_and_is_read_back(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).write_document("plan", "# P")
    problems = [{"kind": "script", "message": "boom"}]
    body = {"target": "doc/plan", "version": "v1", "problems": problems}
    host = "shop.localhost"
    assert client.call("POST", "/api/report", host, body)[0] == 400
    assert client.call("POST", "/api/report", host, body, origin=f"http://{host}")[0] == 200
    report = client.call("GET", "/api/report?target=doc/plan", host)[1]["report"]
    assert report["problems"] == [{"kind": "script", "message": "boom", "number": None}]
    older: dict[str, Any] = {"slug": "plan", "version": "v2", "problems": []}
    assert client.call("POST", "/api/report", host, older, origin=f"http://{host}")[0] == 200
    assert client.call("GET", "/api/report?target=doc/plan", host)[1]["report"]["version"] == "v2"


def test_the_served_page_has_the_data_once_and_a_new_version(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    project.write_document("brief", "# Brief\n\n```react\nexport default () => <p>hi</p>;\n```\n")
    host = f"shop.localhost:{client.port}"
    _, plain = client.call("GET", "/docs/brief.html", host)
    source = folder / "x.csv"
    source.write_text("a\n1\n")
    project.add_data("brief", source)
    _, with_file = client.call("GET", "/docs/brief.html", host)
    assert "window.deskcData=" not in plain
    assert with_file.count('{"x.csv":[{"a":1}]}') == 1
    version = re.compile(r'version: "([0-9a-f]{16})"')
    old, new = version.search(plain), version.search(with_file)
    assert old and new
    assert old[1] != new[1]


def test_a_document_with_a_picture_gets_the_image_view_and_one_without_does_not(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    project.write_document("plain", "# Plain\n\nwords\n")
    project.write_document("pic", "# Pic\n\n![a chart](assets/chart.png)\n")
    host = f"shop.localhost:{client.port}"
    assert "data-deskc-view" not in client.call("GET", "/docs/plain.html", host)[1]
    page = client.call("GET", "/docs/pic.html", host)[1]
    assert page.count("data-deskc-view]{position:fixed") == 1
    assert "window.deskcDocument" in page


def test_an_answer_needs_the_boards_own_page_and_a_question_the_document_asks(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    project.write_document(
        "plan", "# Plan\n\n```ask\nquestion: Which?\nid: pick\noptions: [A, B]\n```\n"
    )
    host = f"shop.localhost:{client.port}"
    own = f"http://{host}"
    body = {"target": "doc/plan", "ask": "pick", "choices": ["A"]}
    assert client.call("POST", "/api/answer", host, body)[0] == 400  # no Origin
    assert client.call("POST", "/api/answer", host, body, origin="http://evil.test")[0] == 403
    assert project.load_notes() == []
    for bad in (
        {**body, "ask": "other"},
        {**body, "choices": ["C"]},
        {**body, "choices": [1]},
        {**body, "target": "design/x"},
        {**body, "target": "doc/missing"},
    ):
        assert client.call("POST", "/api/answer", host, bad, origin=own, board=True)[0] == 400
    # the board's own header: a frame cannot send it, so a post without it is refused
    assert client.call("POST", "/api/answer", host, body, origin=own)[0] == 400
    assert client.call("POST", "/api/answer", host, body, origin=own, board=True)[0] == 200
    assert client.call("POST", "/api/answer", host, body, origin=own, board=True)[0] == 400  # again
    (note,) = project.load_notes()
    assert (note.kind, note.ask_id, note.text) == ("answer", "pick", "A")
    page = client.call("GET", "/docs/plan.html", host)[1]
    assert 'window.deskcAnswers={"pick":["A"]};' in page
    assert "deskc-ask-state" in page
    assert "window.deskcAnswers=" not in client.call("GET", "/docs/plan.html?print=1", host)[1]


def test_a_document_page_listens_for_the_readers_look(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).write_document("plain", "# Plain\n\nwords\n")
    page = client.call("GET", "/docs/plain.html", f"shop.localhost:{client.port}")[1]
    assert 'm.deskc === "look"' in page
    assert "--measure:700px" in page
    assert "data-style=editorial" in page


def test_the_print_route_names_the_page_by_the_document(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).write_document("brief", "# The brief")
    host = f"shop.localhost:{client.port}"
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", granted("/docs/brief.html?print=1"), headers={"Host": host})
    body = connection.getresponse().read()
    connection.close()
    assert b"<title>The brief</title>" in body


def test_the_reader_style_is_set_before_the_first_paint(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).write_document("plain", "# Plain\n\nwords\n")
    host = f"shop.localhost:{client.port}"
    sans = client.call("GET", "/docs/plain.html?style=sans", host)[1]
    assert "dataset.style = 'sans'" in sans
    assert "dataset.style = '" not in client.call("GET", "/docs/plain.html", host)[1]
    assert "dataset.style = '" not in client.call("GET", "/docs/plain.html?style=x'", host)[1]


def test_the_board_page_has_the_fonts_and_the_search_box(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    page = client.call("GET", "/", host)[1]
    assert '<link rel="stylesheet" href="/vendor/fonts/fonts.css">' in page
    assert 'id="side-search"' in page
    assert 'id="side-count"' not in page


def fetch(client: Client, path: str) -> tuple[int, str | None, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", granted(path), headers={"Host": "shop.localhost"})
    reply = connection.getresponse()
    out = (reply.status, reply.getheader("Access-Control-Allow-Origin"), reply.read())
    connection.close()
    return out


def test_the_pdf_is_sent_only_with_the_token_of_its_page(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    make_spaces_repo(folder)
    register(client, folder)
    slug = "papers-flaky-note"
    assert fetch(client, f"/docs/{slug}.pdf")[0] == 404
    assert fetch(client, f"/docs/{slug}.pdf?t=wrong")[0] == 404
    status, cors, data = fetch(client, f"/docs/{slug}.pdf?t={pdf_token(slug)}")
    assert (status, cors) == (200, "*")
    assert data.startswith(b"%PDF")
    # The token of one file does not open another, and a notebook is never sent as a PDF.
    assert fetch(client, f"/docs/nb-ci-analysis.pdf?t={pdf_token('nb-ci-analysis')}")[0] == 404


def test_the_page_of_a_pdf_holds_its_token(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    make_spaces_repo(folder)
    register(client, folder)
    page = fetch(client, "/docs/papers-flaky-note.html")[2].decode()
    assert f'data-token="{pdf_token("papers-flaky-note")}"' in page


def make_spaces_repo(root: Path) -> None:
    """A repository with a PDF and a notebook in two spaces of ``deskc.toml``."""
    (root / "nb").mkdir()
    (root / "nb" / "ci-analysis.ipynb").write_text(
        json.dumps({"nbformat": 4, "metadata": {}, "cells": []})
    )
    (root / "papers").mkdir()
    (root / "papers" / "flaky_note.pdf").write_bytes(b"%PDF-1.4\n%fake\n")
    (root / "deskc.toml").write_text(
        '[[space]]\nname = "nb"\npath = "nb"\ninclude = "*.ipynb"\n'
        '[[space]]\nname = "papers"\npath = "papers"\ninclude = "*.pdf"\n'
    )


def post_export(
    client: Client, body: dict[str, object], *, origin: bool = True
) -> http.client.HTTPResponse:
    host = f"shop.localhost:{client.port}"
    headers = {"Host": host, "Content-Type": "application/json"}
    if origin:
        headers["Origin"] = f"http://{host}"
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=10)
    connection.request("POST", "/api/export", json.dumps(body), headers)
    return connection.getresponse()


def test_the_route_sends_the_file_to_a_page_of_the_board(
    hub_client: tuple[Client, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_browser: Callable[[str], Path],
) -> None:
    client, folder = hub_client
    (folder / "product" / "docs").mkdir(parents=True)
    (folder / "product" / "docs" / "brief.md").write_text("# Brief\n")
    register(client, folder)
    seen = tmp_path / "seen.txt"
    body = f"open(out, 'wb').write(b'%PDF-1.4 ok'); open({str(seen)!r}, 'w').write(sys.argv[-1])"
    monkeypatch.setenv("DESKC_BROWSER", str(fake_browser(body)))
    reply = post_export(client, {"slug": "brief", "paper": "letter", "style": "serif"})
    assert reply.status == 200
    assert reply.getheader("Content-Type") == "application/pdf"
    assert reply.getheader("Content-Disposition") == 'attachment; filename="brief.pdf"'
    assert reply.read() == b"%PDF-1.4 ok"
    assert "/docs/brief.html?print=1&export=1&paper=letter&style=serif&ht=" in seen.read_text()


@pytest.mark.parametrize(
    ("body", "origin", "words"),
    [
        ({"slug": "brief"}, False, "not an export from this board"),
        ({"slug": "nope"}, True, "unknown document"),
        ({"slug": "../x"}, True, "unknown document"),
        ({"slug": "brief", "paper": "a0"}, True, "paper must be one of"),
    ],
)
def test_the_route_refuses_what_it_cannot_export(
    hub_client: tuple[Client, Path],
    body: dict[str, object],
    origin: bool,  # noqa: FBT001 (a parametrized value)
    words: str,
) -> None:
    client, folder = hub_client
    (folder / "product" / "docs").mkdir(parents=True)
    (folder / "product" / "docs" / "brief.md").write_text("# Brief\n")
    register(client, folder)
    reply = post_export(client, body, origin=origin)
    assert reply.status == 400
    assert words in json.loads(reply.read())["error"]


def test_a_pdf_file_is_not_exported_again(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    make_spaces_repo(folder)
    register(client, folder)
    reply = post_export(client, {"slug": "papers-flaky-note"})
    assert reply.status == 400
    assert "PDF file already" in json.loads(reply.read())["error"]


def test_a_failed_export_says_why(
    hub_client: tuple[Client, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, folder = hub_client
    (folder / "product" / "docs").mkdir(parents=True)
    (folder / "product" / "docs" / "brief.md").write_text("# Brief\n")
    register(client, folder)
    monkeypatch.setenv("DESKC_BROWSER", str(tmp_path / "missing"))
    reply = post_export(client, {"slug": "brief"})
    assert reply.status == 503
    assert "DESKC_BROWSER" in json.loads(reply.read())["error"]


def print_page(client: Client, query: str) -> str:
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=5)
    connection.request(
        "GET", granted(f"/docs/brief.html?{query}"), headers={"Host": "shop.localhost"}
    )
    return connection.getresponse().read().decode()


def test_the_page_that_the_browser_prints_does_not_open_a_dialog(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    (folder / "product" / "docs").mkdir(parents=True)
    (folder / "product" / "docs" / "brief.md").write_text("# Brief\n")
    register(client, folder)
    exported = print_page(client, "print=1&export=1&paper=letter")
    assert "@page{size:letter}" in exported
    assert "print();" not in exported
    assert "print();" in print_page(client, "print=1")  # the Print button still opens the dialog
    assert "size:letter" not in print_page(client, "print=1&paper=letter")


def test_a_slide_deck_keeps_the_size_of_its_slides(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    (folder / "product" / "docs").mkdir(parents=True)
    (folder / "product" / "docs" / "brief.md").write_text(
        "---\nslides: true\n---\n# One\n\n---\n\n# Two\n"
    )
    register(client, folder)
    deck = print_page(client, "print=1&export=1&paper=a4")
    assert "@page{size:1280px 720px" in deck
    assert "@page{size:a4}" not in deck


@pytest.mark.skipif(find_browser() is None, reason="no Chrome, Chromium or Edge here")
def test_a_real_browser_makes_a_pdf_of_a_document(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    (folder / "product" / "docs").mkdir(parents=True)
    (folder / "product" / "docs" / "brief.md").write_text("# Brief\n\nPrice $x^2 + 1$ today.\n")
    register(client, folder)
    reply = post_export(client, {"slug": "brief"})
    data = reply.read()
    assert reply.status == 200
    assert data.startswith(b"%PDF")
    assert b"/Type /Page" in data


def test_the_watcher_survives_an_exception_and_keeps_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing publish_file_changes does not end the watcher; the next pass still runs."""
    import deskc.server as srv

    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    folder = tmp_path / "proj"
    (folder / "product").mkdir(parents=True)
    boards.add(folder)

    calls: list[bool] = []

    def patched_publish(board: ProjectBoard) -> None:
        if not calls:
            calls.append(True)
            raise RuntimeError("boom")
        calls.append(False)

    sleep_count = [0]

    class MockTime:
        @staticmethod
        def sleep(_seconds: float) -> None:
            sleep_count[0] += 1
            if sleep_count[0] > 2:
                raise KeyboardInterrupt

        @staticmethod
        def monotonic() -> float:
            return time.monotonic()

    monkeypatch.setattr(srv, "publish_file_changes", patched_publish)
    monkeypatch.setattr(srv, "time", MockTime)

    with pytest.raises(KeyboardInterrupt):
        watch_files(boards)

    assert True in calls, "first call should have raised"
    assert False in calls, "second call should have run after the exception"


def test_the_api_status_includes_watcher_timing(hub_client: tuple[Client, Path]) -> None:
    """The /api/status endpoint reports watcher_pass_seconds per project."""
    client, folder = hub_client
    register(client, folder)
    status, data = client.call("GET", "/api/status", "localhost")
    assert status == 200
    projects: list[dict[str, Any]] = data["projects"]
    project = next(p for p in projects if p["name"] == "shop")
    assert "watcher_pass_seconds" in project
    assert isinstance(project["watcher_pass_seconds"], float)


def test_a_slow_watcher_pass_is_logged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A watcher pass that takes more than 100 ms is logged as a warning."""
    import deskc.server as srv

    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    folder = tmp_path / "proj"
    (folder / "product").mkdir(parents=True)
    boards.add(folder)

    monotonic_values = iter([0.0, 0.2, 0.2])
    sleep_count = [0]

    class MockTime:
        @staticmethod
        def sleep(_seconds: float) -> None:
            sleep_count[0] += 1
            if sleep_count[0] > 1:
                raise KeyboardInterrupt

        @staticmethod
        def monotonic() -> float:
            return next(monotonic_values, 0.2)

    warnings: list[tuple[object, ...]] = []

    def _no_publish(_board: Any) -> None:
        pass

    def _capture_warning(*a: object) -> None:
        warnings.append(a)

    monkeypatch.setattr(srv, "publish_file_changes", _no_publish)
    monkeypatch.setattr(srv, "time", MockTime)
    monkeypatch.setattr(srv.LOG, "warning", _capture_warning)

    with pytest.raises(KeyboardInterrupt):
        watch_files(boards)

    assert any("slow watcher pass" in str(a[0]) for a in warnings)


def test_a_space_file_change_reaches_the_feed_as_a_space_path(tmp_path: Path) -> None:
    """A file in a deskc.toml space generates a files message with path starting with 'space/'."""
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    folder = tmp_path / "shop"
    (folder / "nb").mkdir(parents=True)
    nb = folder / "nb" / "analysis.ipynb"
    nb.write_text(json.dumps({"nbformat": 4, "metadata": {}, "cells": []}))
    touch(nb, 1_000_000)
    (folder / "deskc.toml").write_text('[[space]]\nname = "nb"\npath = "nb"\ninclude = "*.ipynb"\n')
    board = boards.add(folder)
    page = board.feed.subscribe()

    publish_file_changes(board)  # first pass: snapshot only
    assert drain(page) == []

    touch(nb, 2_000_000)
    publish_file_changes(board)

    messages = drain(page)
    assert [m["type"] for m in messages] == ["files"]
    paths = [c["path"] for c in messages[0]["changes"]]
    assert any(p.startswith("space/") for p in paths)


def test_a_space_notebook_with_invalid_json_returns_404(hub_client: tuple[Client, Path]) -> None:
    """While a notebook is being written (invalid JSON) the server returns 404.

    The board skips the reload and retries when the write completes, so the person never
    sees a blank frame or an error paragraph.
    """
    client, folder = hub_client
    (folder / "nb").mkdir()
    (folder / "nb" / "analysis.ipynb").write_text("{not json}")
    (folder / "deskc.toml").write_text('[[space]]\nname = "nb"\npath = "nb"\ninclude = "*.ipynb"\n')
    register(client, folder)
    # The notebook appears in the listing (title falls back to the stem) but its page returns 404
    # because strict mode in notebook_html raises ValueError for invalid JSON.
    assert fetch(client, "/docs/nb-analysis.html")[0] == 404
    # Once the write completes with valid JSON the page returns 200.
    (folder / "nb" / "analysis.ipynb").write_text(
        json.dumps({"nbformat": 4, "metadata": {}, "cells": []})
    )
    assert fetch(client, "/docs/nb-analysis.html")[0] == 200


def test_several_changed_files_in_one_pass_give_one_message(tmp_path: Path) -> None:
    """When multiple files change between watcher passes, they arrive in one batched message.

    Before step 3 of DK-6 each file change was its own message; now they are grouped.
    """
    boards = Boards(Registry(tmp_path / "state" / "projects.json"))
    folder = tmp_path / "shop"
    (folder / "product").mkdir(parents=True)
    board = boards.add(folder)
    names = ["alpha", "beta", "gamma"]
    for name in names:
        board.project.write_document(name, f"# {name.capitalize()}\n\ntext")
    for path in board.project.docs.iterdir():
        touch(path, 1_000_000)
    page = board.feed.subscribe()

    publish_file_changes(board)  # first pass: snapshot only
    assert drain(page) == []

    for path in board.project.docs.iterdir():
        touch(path, 2_000_000)
    publish_file_changes(board)

    messages = drain(page)
    # All changes must arrive in a single "files" message, not one per file.
    assert [m["type"] for m in messages] == ["files"]
    assert len(messages[0]["changes"]) == len(names)


def test_the_board_page_uses_web_locks_for_leader_election(
    hub_client: tuple[Client, Path],
) -> None:
    """The board page uses navigator.locks.request so only one tab holds the EventSource.

    Before step 4 of DK-6 every tab opened its own EventSource; a browser with 7+ tabs
    would hit the HTTP/1.x connection limit and hang.
    """
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    page = client.call("GET", "/", host)[1]
    assert "navigator.locks.request" in page
    assert 'BroadcastChannel("deskc-events")' in page


def test_head_on_a_space_doc_page_returns_200_not_501(hub_client: tuple[Client, Path]) -> None:
    """The server handles HEAD on a space doc URL and returns 200 (not 501).

    The page script sends a GET to check whether the file is ready before reloading the frame.
    Previously HEAD was used and the server had no do_HEAD handler, returning 501, causing the
    reload to retry every second and flood hub.log.
    """
    client, folder = hub_client
    (folder / "nb").mkdir()
    (folder / "nb" / "analysis.ipynb").write_text(
        json.dumps({"nbformat": 4, "metadata": {}, "cells": []})
    )
    (folder / "deskc.toml").write_text('[[space]]\nname = "nb"\npath = "nb"\ninclude = "*.ipynb"\n')
    register(client, folder)
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request(
        "HEAD", granted("/docs/nb-analysis.html"), headers={"Host": "shop.localhost"}
    )
    status = connection.getresponse().status
    connection.close()
    assert status == 200


def test_the_board_page_script_sets_needs_refresh_for_space_file_changes(
    hub_client: tuple[Client, Path],
) -> None:
    """The board page refreshes the document list when a space file is added or removed.

    Before 0.1.96 the space/ branch in _handleMessage called reloadSpaceDocDebounced but
    did not set needsRefresh, so a new notebook added to a space appeared in /api/board
    but the page list never updated.
    """
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    page = client.call("GET", "/", host)[1]
    # The space/ branch must both reload the open doc AND trigger a list refresh.
    # On 0.1.95 the branch ended after reloadSpaceDocDebounced without setting needsRefresh.
    assert "reloadSpaceDocDebounced(c.path.slice(6)); needsRefresh = true;" in page


def _listed_then_removed(monkeypatch: pytest.MonkeyPatch, root: Path) -> str:
    """A space of two files, one removed after it was listed. Returns the id of that one."""
    (root / "notes").mkdir()
    (root / "notes" / "stays.md").write_text("# Stays\n")
    (root / "notes" / "goes.md").write_text("# Goes\n")
    (root / "deskc.toml").write_text('[[space]]\nname = "n"\npath = "notes"\n')
    listed = Project("shop", root).outside()

    def as_listed(_self: Project) -> dict[str, spaces.Outside]:
        return listed

    monkeypatch.setattr(Project, "outside", as_listed)
    (root / "notes" / "goes.md").unlink()
    return "n-goes"


def test_a_space_file_removed_after_the_listing_is_left_out_of_the_board(
    hub_client: tuple[Client, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, folder = hub_client
    register(client, folder)
    _listed_then_removed(monkeypatch, folder)
    status, data = client.call("GET", "/api/board", "shop.localhost")
    assert status == 200
    assert [d["slug"] for d in data["docs"]] == ["n-stays"]


def test_the_page_of_a_removed_space_file_answers_404(
    hub_client: tuple[Client, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, folder = hub_client
    register(client, folder)
    gone = _listed_then_removed(monkeypatch, folder)
    status, _ = client.call("GET", f"/docs/{gone}.html", "shop.localhost")
    assert status == 404


def test_the_watcher_and_the_search_pass_over_a_removed_space_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = _listed_then_removed(monkeypatch, tmp_path)
    project = Project("shop", tmp_path)
    assert f"space/{gone}" not in project.snapshot()
    assert "space/n-stays" in project.snapshot()
    assert [h.slug for h in SearchIndex().search(project, "stays")] == ["n-stays"]


def test_a_file_removed_while_a_space_is_sorted_by_time_does_not_fail_the_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "goes.md").write_text("# Goes\n")

    def removed_after_the_check(_root: Path, _real: Path, path: Path) -> bool:
        path.unlink()
        return True

    monkeypatch.setattr(spaces, "_inside", removed_after_the_check)
    space = spaces.Space("n", "notes", order="updated")
    assert [o.id for o in spaces.scan(tmp_path, (space,), set())] == ["n-goes"]


def test_the_board_page_tries_its_first_load_again(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    status, page = client.call("GET", "/", "shop.localhost")
    assert status == 200
    assert "refresh().then(started, () => {" in str(page)
    assert "setTimeout(start, 2000);" in str(page)


def test_the_board_page_stops_asking_for_a_removed_space_file() -> None:
    page = (Path(server_module.__file__).parent / "static" / "index.html").read_text()
    assert 'c.what === "removed") { stopSpaceReload(c.path.slice(6));' in page
    assert "!docs.some(d => d.slug === id)) return;" in page


def test_a_burst_of_pages_waits_in_line_while_the_hub_is_busy(tmp_path: Path) -> None:
    server = make_server(0, Boards(Registry(tmp_path / "projects.json")))
    assert server is not None
    waiting: list[socket.socket] = []
    try:
        # Nothing accepts yet. With the default queue of 5, the seventh connect times out.
        address = ("127.0.0.1", server.server_port)
        waiting.extend(socket.create_connection(address, timeout=1) for _ in range(100))
    finally:
        for one in waiting:
            one.close()
        server.server_close()


def test_requests_that_wait_together_share_one_board() -> None:
    shared, entered = server_module.Shared(), threading.Event()
    made: list[int] = []
    release = threading.Event()

    def make() -> bytes:
        made.append(1)
        entered.set()
        release.wait(timeout=5)
        return b"board"

    got: list[bytes] = []
    pages = [threading.Thread(target=lambda: got.append(shared.get(lambda: 1, make)))]
    pages[0].start()
    assert entered.wait(timeout=5)
    pages += [
        threading.Thread(target=lambda: got.append(shared.get(lambda: 1, make))) for _ in range(20)
    ]
    for page in pages[1:]:
        page.start()
    release.set()
    for page in pages:
        page.join(timeout=5)
    assert made == [1]
    assert got == [b"board"] * len(pages)


def test_a_change_to_the_files_shows_in_the_next_board(hub_client: tuple[Client, Path]) -> None:
    client, folder = hub_client
    register(client, folder)
    (folder / "nb").mkdir()
    (folder / "deskc.toml").write_text('[[space]]\nname = "n"\npath = "nb"\n')
    project = Project("shop", folder)
    project.write_document("plan", "# Plan\n")

    def docs() -> dict[str, tuple[str, bool]]:
        status, data = client.call("GET", "/api/board", "shop.localhost")
        assert status == 200
        return {d["slug"]: (d["title"], d["changed"]) for d in data["docs"]}

    assert docs() == {"plan": ("Plan", False)}
    project.write_document("plan", "# Plan two\n")
    assert docs() == {"plan": ("Plan two", True)}
    project.mark_read("plan")  # only the hidden copy goes
    assert docs() == {"plan": ("Plan two", False)}
    (folder / "nb" / "a.md").write_text("# A\n")
    assert set(docs()) == {"plan", "n-a"}
    (folder / "nb" / "a.md").write_text("# A, edited\n")
    assert docs()["n-a"] == ("A, edited", False)
    (folder / "nb" / "a.md").unlink()
    assert set(docs()) == {"plan"}
    (folder / "deskc.toml").write_text("not toml [")
    _status, data = client.call("GET", "/api/board", "shop.localhost")
    assert data["spaces"]["problem"]


def test_a_page_that_says_it_is_here_reaches_the_other_pages(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    host = f"shop.localhost:{client.port}"
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", "/events", headers={"Host": host})
    reply = connection.getresponse()
    assert reply.fp is not None
    reply.fp.readline()  # hello
    reply.fp.readline()
    who = {"id": "g1", "name": "Guest-abc", "color": "#2f5bea"}
    assert client.call("POST", "/api/presence", host, {**who, "type": "files"})[0] == 200
    message = json.loads(reply.fp.readline().decode().removeprefix("data: "))
    assert message == {"type": "presence", **who}
    assert client.call("POST", "/api/presence", host, {"id": "g1"})[0] == 400
    connection.close()


def test_the_key_value_is_in_no_api_answer_and_no_log_line(
    hub_client: tuple[Client, Path], tmp_path: Path
) -> None:
    sentinel = "sk-ant-SENTINEL-never-in-an-answer-9876543210"
    key = tmp_path / "anthropic.key"
    key.write_text(sentinel + "\n")
    key.chmod(0o600)
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().with_name("config.toml").write_text(f'anthropic_api_key_file = "{key}"\n')
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).propose_option("home", "a", PAGE, "first", view="web:/")
    host = f"shop.localhost:{client.port}"
    seen: list[str] = []
    paths = ["/api/ping", "/api/status", "/api/projects", "/api/board", "/api/designs"]
    paths += ["/api/docs", "/api/spaces", "/api/notes", "/api/shots", "/api/catalog"]
    paths += ["/api/pdfs", "/api/search?q=sk-ant", "/api/notebook-looks"]
    for path in paths:
        status, body = client.call("GET", path, host)
        seen.append(f"{status} {json.dumps(body) if not isinstance(body, str) else body}")
    log = hub_module.log_path()
    seen.append(log.read_text() if log.exists() else "")
    assert sentinel not in "\n".join(seen)


def test_an_env_file_value_is_in_no_api_answer_and_no_log_line(
    hub_client: tuple[Client, Path],
) -> None:
    sentinel = "SENTINEL-env-never-in-an-answer-5544332211"
    env_file = config_path().with_name("env.toml")
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(f'ANTHROPIC_API_KEY = "{sentinel}"\n')
    env_file.chmod(0o600)
    client, folder = hub_client
    register(client, folder)
    Project("shop", folder).propose_option("home", "a", PAGE, "first", view="web:/")
    host = f"shop.localhost:{client.port}"
    seen: list[str] = []
    paths = ["/api/ping", "/api/status", "/api/projects", "/api/board", "/api/designs"]
    paths += ["/api/docs", "/api/spaces", "/api/notes", "/api/shots", "/api/catalog"]
    paths += ["/api/pdfs", "/api/search?q=SENTINEL", "/api/notebook-looks"]
    for path in paths:
        status, body = client.call("GET", path, host)
        seen.append(f"{status} {json.dumps(body) if not isinstance(body, str) else body}")
    log = hub_module.log_path()
    seen.append(log.read_text() if log.exists() else "")
    assert sentinel not in "\n".join(seen)


def test_an_answer_from_a_document_with_its_own_code_waits_for_the_person(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    register(client, folder)
    project = Project("shop", folder)
    ask = "```ask\nquestion: Which?\nid: pick\noptions: [A, B]\n```\n"
    project.write_document("plan", "# Plan\n\n" + ask)
    project.write_document(
        "coded", "# Coded\n\n" + ask + "\n```react\nexport default () => <p/>;\n```\n"
    )
    host = f"shop.localhost:{client.port}"
    own = f"http://{host}"
    body = {"ask": "pick", "choices": ["A"]}
    plain, coded = {**body, "target": "doc/plan"}, {**body, "target": "doc/coded"}
    # a page with only the scripts of deskc: the press of the person is the proof
    assert client.call("POST", "/api/answer", host, plain, origin=own, board=True)[0] == 200
    # a page with the author's code: the hub asks the board to draw a confirm first
    status, reply = client.call("POST", "/api/answer", host, coded, origin=own, board=True)
    assert (status, reply["confirm"]) == (409, True)
    assert [n.target for n in project.load_notes()] == ["doc/plan"]
    confirmed = {**coded, "confirmed": True}
    assert client.call("POST", "/api/answer", host, confirmed, origin=own, board=True)[0] == 200
    assert [n.target for n in project.load_notes()] == ["doc/plan", "doc/coded"]
