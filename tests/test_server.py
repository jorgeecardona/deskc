"""The server sends file changes and presence to every open page."""

import time
from pathlib import Path

import pytest

from deskc import store
from deskc.server import Hub, start

PAGE = "<!doctype html><p>hello</p>"


def test_hub_sends_each_message_to_every_subscriber() -> None:
    hub = Hub()
    first, second = hub.subscribe(), hub.subscribe()
    hub.publish({"type": "file", "path": "designs/home.yaml"})
    assert (
        first.get_nowait() == second.get_nowait() == {"type": "file", "path": "designs/home.yaml"}
    )


def test_hub_stops_sending_to_a_page_that_left() -> None:
    hub = Hub()
    gone = hub.subscribe()
    hub.unsubscribe(gone)
    hub.publish({"type": "file", "path": "x"})
    assert gone.empty()


def test_a_changed_file_is_seen_by_the_watcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store, "DESIGNS", tmp_path / "designs")
    monkeypatch.setattr(store, "DOCS", tmp_path / "docs")
    store.propose_option("home", "a", PAGE, "first", view="web:/")
    before = store.snapshot()
    time.sleep(0.02)  # a later mtime than the first write
    store.propose_option("home", "a", PAGE + "<b>x</b>", "second")
    after = store.snapshot()
    changed = {name for name in after if after[name] != before.get(name)}
    assert changed == {"designs/home.yaml", "designs/home/a.html"}


def test_start_serves_once_per_port() -> None:
    first = start(0)
    assert first is not None
    port = first.server_address[1]
    assert start(port) is None
    first.shutdown()


def test_start_logs_where_the_board_is(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="deskc")
    running = start(0)
    assert running is not None
    running.shutdown()
    text = caplog.text
    assert "board: http://127.0.0.1:" in text
    assert "watching" in text
