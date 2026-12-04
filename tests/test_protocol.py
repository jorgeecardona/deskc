"""The MCP server answers the protocol with the standard library only."""

import io
import json
from pathlib import Path
from typing import Any

import pytest

from deskc.mcp_server import PROTOCOL_VERSIONS, SESSION, answer, configure, run

PAGE = "<!doctype html><p>hello</p>"


@pytest.fixture(autouse=True)
def board(tmp_path: Path) -> Path:
    configure(tmp_path)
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
        "patch_option",
        "point_at",
        "propose_option",
        "read_document",
        "write_design_css",
        "write_document",
    ]


def test_call_writes_the_files() -> None:
    args = {"design": "home", "option_id": "a", "html": PAGE, "note": "n", "view": "web:/"}
    result = ask("tools/call", {"name": "propose_option", "arguments": args})["result"]
    assert result["isError"] is False
    assert result["content"][0]["text"] == "wrote option a of design home"
    assert (SESSION.project.designs / "home.yaml").exists()


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        ({"design": "../x", "option_id": "a", "html": PAGE, "note": "n"}, "lowercase"),
        ({"design": "x", "option_id": "a", "html": PAGE}, "missing argument: note"),
        ({"design": "x", "option_id": "a", "html": PAGE, "note": 1}, "must be a string"),
        ({"design": "x", "option_id": "a", "html": PAGE, "note": "n", "z": 1}, "unknown argument"),
        (
            {"design": "x", "option_id": "a", "html": PAGE, "note": "n", "width": "wide"},
            "whole number",
        ),
        (
            {"design": "x", "option_id": "a", "html": PAGE, "note": "n", "width": True},
            "whole number",
        ),
        (
            {"design": "x", "option_id": "a", "html": PAGE, "note": "n", "view": "w", "width": 100},
            "width must be",
        ),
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


def test_width_reaches_the_file_and_the_tool_schema() -> None:
    args = {
        "design": "home",
        "option_id": "a",
        "html": PAGE,
        "note": "n",
        "view": "web:/",
        "width": 1280,
    }
    assert (
        ask("tools/call", {"name": "propose_option", "arguments": args})["result"]["isError"]
        is False
    )
    assert SESSION.project.load_designs()[0].options[0].width == 1280
    tool = next(t for t in ask("tools/list")["result"]["tools"] if t["name"] == "propose_option")
    assert tool["inputSchema"]["properties"]["width"]["minimum"] == 320


def test_css_and_patch_tools_edit_the_files() -> None:
    page = "<!doctype html><link rel=stylesheet href=shared.css><h1>One</h1>"
    propose = {"design": "home", "option_id": "a", "html": page, "note": "n", "view": "web:/"}
    ask("tools/call", {"name": "propose_option", "arguments": propose})
    css = ask(
        "tools/call",
        {"name": "write_design_css", "arguments": {"design": "home", "css": "h1{color:red}"}},
    )
    assert css["result"]["isError"] is False
    patch = {"design": "home", "option_id": "a", "find": "<h1>One</h1>", "replace": "<h1>Two</h1>"}
    assert (
        ask("tools/call", {"name": "patch_option", "arguments": patch})["result"]["isError"]
        is False
    )
    assert "<h1>Two</h1>" in (SESSION.project.designs / "home" / "a.html").read_text()
    twice = {**patch, "find": "<"}
    bad = ask("tools/call", {"name": "patch_option", "arguments": twice})["result"]
    assert bad["isError"] is True
    assert "matches" in bad["content"][0]["text"]
