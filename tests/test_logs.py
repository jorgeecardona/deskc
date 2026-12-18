"""The Settings panel reads the end of the hub log, for the board page only."""

import http.client
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc import __version__, hub
from deskc.projects import Registry
from deskc.server import LOG_BYTES, LOG_LINES, Boards, make_server
from test_server import Client, register

BOARD = {"X-Deskc-Board": "1"}


@pytest.fixture(autouse=True)
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "hubstate"
    folder.mkdir()
    monkeypatch.setenv("DESKC_STATE", str(folder))
    return folder


@pytest.fixture
def hub_client(tmp_path: Path) -> Iterator[tuple[Client, Path]]:
    server = make_server(0, Boards(Registry(tmp_path / "projects.json")))
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tmp_path / "shop"
    (folder / "product").mkdir(parents=True)
    yield Client(server.server_address[1]), folder
    server.shutdown()
    server.server_close()


def get(client: Client, host: str, headers: dict[str, str]) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("GET", "/api/logs", headers={"Host": host, **headers})
    reply = connection.getresponse()
    body = reply.read()
    connection.close()
    return reply.status, body


def test_the_board_page_reads_the_last_lines_with_version_and_path(
    hub_client: tuple[Client, Path], state: Path
) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    (state / "hub.log").write_text("\n".join(f"line {n}" for n in range(500)) + "\n")
    status, body = get(client, host, BOARD)
    data = json.loads(body)
    assert status == 200
    assert data["version"] == __version__
    assert data["path"] == str(state / "hub.log")
    lines = data["text"].splitlines()
    assert len(lines) == LOG_LINES
    assert lines[-1] == "line 499"


def test_a_sandboxed_frame_of_a_document_cannot_read_the_log(
    hub_client: tuple[Client, Path], state: Path
) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    (state / "hub.log").write_text("secret /home/someone/file\n")
    own = f"http://{host}"
    # No header, no cookie, an opaque origin: what a plain fetch from the frame sends.
    assert get(client, host, {"Origin": "null", "Sec-Fetch-Site": "cross-site"})[0] == 403
    assert get(client, host, {})[0] == 403
    # Even with the header (a browser would stop it at the preflight), the origin is refused.
    sent = {**BOARD, "Origin": "null", "Sec-Fetch-Site": "cross-site"}
    status, body = get(client, host, sent)
    assert status == 403
    assert b"secret" not in body
    assert get(client, host, {**BOARD, "Origin": "http://evil.example"})[0] == 403
    assert get(client, host, {**BOARD, "Sec-Fetch-Site": "same-site"})[0] == 403
    assert get(client, host, {**BOARD, "Origin": own, "Sec-Fetch-Site": "same-origin"})[0] == 200


def test_a_document_frame_has_no_cors_door_to_the_log(
    hub_client: tuple[Client, Path],
) -> None:
    client, folder = hub_client
    host = f"{register(client, folder)}.localhost:{client.port}"
    connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=3)
    connection.request("OPTIONS", "/api/logs", headers={"Host": host, "Origin": "null"})
    reply = connection.getresponse()
    assert reply.getheader("Access-Control-Allow-Origin") is None
    connection.close()


def test_a_big_log_is_cut_to_the_size_cap_on_a_line_start(state: Path) -> None:
    (state / "hub.log").write_text("x" * 100 + "\n" + "y" * 100 + "\n" * 1 + "z" * LOG_BYTES * 2)
    text = hub.read_log(LOG_LINES, LOG_BYTES)
    assert len(text.encode()) <= LOG_BYTES
    assert set(text) == {"z"}


def test_no_log_file_gives_empty_text(state: Path) -> None:
    assert hub.read_log(LOG_LINES, LOG_BYTES) == ""


def test_the_page_has_a_settings_button_and_a_logs_panel() -> None:
    page = (Path(hub.__file__).parent / "static" / "index.html").read_text()
    for needle in ('id="settings-open"', 'id="log-copy"', 'id="log-refresh"', '"X-Deskc-Board"'):
        assert needle in page
