"""The board is its own process: it starts once, stays up, and is found again."""

import json
import socket
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from deskc import board


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("DESKC_STATE", str(tmp_path / "state"))
    root = tmp_path / "project"
    (root / "product").mkdir(parents=True)
    yield root
    board.stop(root)


def test_the_port_of_a_folder_is_stable_and_differs_between_folders(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    assert board.preferred_port(one) == board.preferred_port(one)
    assert board.preferred_port(one) != board.preferred_port(two)


def test_free_port_skips_a_taken_one() -> None:
    first = board.free_port(board.FIRST_PORT)
    with socket.socket() as taken:
        taken.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        taken.bind(("127.0.0.1", first))
        taken.listen()
        assert board.free_port(first) != first


def test_free_port_reuses_a_port_in_time_wait() -> None:
    first = board.free_port(board.FIRST_PORT)
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", first))
        server.listen()
        client = socket.create_connection(("127.0.0.1", first))
        peer, _ = server.accept()
        peer.close()  # the side that closes first keeps the port in TIME_WAIT
        client.close()
    assert board.free_port(first) == first


def test_ensure_starts_one_board_and_reuses_it(folder: Path) -> None:
    first = board.ensure(folder)
    again = board.ensure(folder)
    assert again == first
    with urllib.request.urlopen(f"{first.url}/api/ping", timeout=2) as reply:  # noqa: S310
        assert json.loads(reply.read())["root"] == str(folder)
    assert board.log_path(folder).exists()


def test_ensure_restarts_a_board_that_was_stopped(folder: Path) -> None:
    first = board.ensure(folder)
    assert board.stop(folder)
    assert not board.answers(first)
    second = board.ensure(folder)
    assert board.answers(second)


def test_stop_without_a_board_says_so(folder: Path) -> None:
    assert board.stop(folder) is False


def test_a_board_of_another_folder_is_not_mine(folder: Path, tmp_path: Path) -> None:
    other = board.ensure(folder)
    stranger = board.Board(str(tmp_path / "else"), other.port, other.pid, other.version)
    assert not board.answers(stranger)


def test_tell_reaches_the_board_and_is_silent_when_there_is_none(folder: Path) -> None:
    message = {"id": "a", "name": "n", "color": "#000", "action": "x", "target": None}
    board.tell(folder, message)  # no board yet: nothing happens, nothing raises
    running = board.ensure(folder)
    board.tell(folder, message)
    with urllib.request.urlopen(f"{running.url}/events", timeout=2) as stream:  # noqa: S310
        first = stream.readline().decode()
    assert '"type": "agent"' in first


def test_ensure_restarts_a_board_older_than_this_deskc(folder: Path) -> None:
    first = board.ensure(folder)
    board.write(folder, board.Board(first.root, first.port, first.pid, "0.0.1"))
    second = board.ensure(folder)
    assert second.pid != first.pid
    assert second.version == board.__version__
    assert board.answers(second)


def test_ensure_leaves_a_newer_board_alone(folder: Path) -> None:
    first = board.ensure(folder)
    newer = board.Board(first.root, first.port, first.pid, "99.0.0")
    board.write(folder, newer)
    assert board.ensure(folder) == newer
