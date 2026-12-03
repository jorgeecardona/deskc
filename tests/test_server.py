"""The server sends file changes and presence to every open page."""

import time
from pathlib import Path

import pytest

from deskc import store
from deskc.server import Hub, agent_message, make_server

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


def test_a_taken_port_gives_no_second_server() -> None:
    first = make_server(0)
    assert first is not None
    assert make_server(first.server_address[1]) is None
    first.server_close()


def test_a_page_that_opens_later_sees_where_the_agent_is() -> None:
    hub = Hub()
    seen = hub.subscribe()
    hub.set_agent(
        agent_message({"id": "a1", "name": "Claude", "color": "#d9772b", "action": "reading"})
    )
    assert seen.get_nowait()["action"] == "reading"
    (known,) = hub.agents_now()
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
