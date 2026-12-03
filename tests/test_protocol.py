"""The MCP server answers the protocol with the standard library only."""

import io
import json
from pathlib import Path
from typing import Any

import pytest

from deskc import store
from deskc.mcp_server import PROTOCOL_VERSIONS, answer, run

PAGE = "<!doctype html><p>hello</p>"


@pytest.fixture(autouse=True)
def board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(store, "PRODUCT", tmp_path / "product")
    monkeypatch.setattr(store, "DESIGNS", tmp_path / "product" / "designs")
    monkeypatch.setattr(store, "DOCS", tmp_path / "product" / "docs")
    return tmp_path


def ask(method: str, params: dict[str, Any] | None = None, id_: int = 1) -> dict[str, Any]:
    reply = answer(json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params}))
    assert reply is not None
    return reply


def test_initialize_echoes_a_known_version_and_names_the_server() -> None:
    result = ask("initialize", {"protocolVersion": "2025-06-18"})["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "deskc"
    assert "tools" in result["capabilities"]


def test_initialize_answers_an_unknown_version_with_the_newest() -> None:
    result = ask("initialize", {"protocolVersion": "1999-01-01"})["result"]
    assert result["protocolVersion"] == PROTOCOL_VERSIONS[0]


def test_a_notification_gets_no_answer() -> None:
    assert answer(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})) is None


def test_tools_list_has_no_choose_tool() -> None:
    names = [t["name"] for t in ask("tools/list")["result"]["tools"]]
    assert sorted(names) == [
        "get_choices",
        "list_artifacts",
        "point_at",
        "propose_option",
        "read_document",
        "write_document",
    ]


def test_call_writes_the_files() -> None:
    args = {"design": "home", "option_id": "a", "html": PAGE, "note": "n", "view": "web:/"}
    result = ask("tools/call", {"name": "propose_option", "arguments": args})["result"]
    assert result["isError"] is False
    assert result["content"][0]["text"] == "wrote option a of design home"
    assert (store.DESIGNS / "home.yaml").exists()


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        ({"design": "../x", "option_id": "a", "html": PAGE, "note": "n"}, "lowercase"),
        ({"design": "x", "option_id": "a", "html": PAGE}, "missing argument: note"),
        ({"design": "x", "option_id": "a", "html": PAGE, "note": 1}, "must be a string"),
        ({"design": "x", "option_id": "a", "html": PAGE, "note": "n", "z": 1}, "unknown argument"),
    ],
)
def test_bad_input_is_a_tool_error_the_agent_can_read(
    arguments: dict[str, Any], reason: str
) -> None:
    result = ask("tools/call", {"name": "propose_option", "arguments": arguments})["result"]
    assert result["isError"] is True
    assert reason in result["content"][0]["text"]


def test_unknown_tool_and_method_are_protocol_errors() -> None:
    assert ask("tools/call", {"name": "choose", "arguments": {}})["error"]["code"] == -32602
    assert ask("nope")["error"]["code"] == -32601


def test_invalid_json_is_a_parse_error() -> None:
    reply = answer("{nope")
    assert reply is not None
    assert reply["error"]["code"] == -32700


def test_run_answers_one_line_per_request() -> None:
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        "",
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
    ]
    out = io.StringIO()
    run(keep=False, stdin=io.StringIO("\n".join(lines) + "\n"), stdout=out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2]
