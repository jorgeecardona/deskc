"""The MCP server exposes the agent's tools and has no way to choose an option."""

import sys
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent

PAGE = "<!doctype html><p>hello</p>"


async def _session_run(root: Path) -> tuple[list[str], str, bool, str]:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from deskc.cli import main; main()", "--root", str(root), "mcp", "--no-board"],
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        names = sorted(t.name for t in (await session.list_tools()).tools)
        ok = await session.call_tool(
            "propose_option",
            {"design": "home", "option_id": "a", "html": PAGE, "note": "n", "view": "web:/"},
        )
        bad = await session.call_tool(
            "propose_option", {"design": "../x", "option_id": "a", "html": PAGE, "note": "n"}
        )
        first = ok.content[0]
        second = bad.content[0]
        assert isinstance(first, TextContent)
        assert isinstance(second, TextContent)
        return names, first.text, bool(bad.is_error), second.text


def test_tools_and_errors(tmp_path: Path) -> None:
    names, ok_text, bad_is_error, bad_text = anyio.run(_session_run, tmp_path)
    assert names == [
        "add_data",
        "add_image",
        "add_space",
        "get_choices",
        "get_feedback",
        "help",
        "lint_file",
        "list_artifacts",
        "list_stories",
        "list_versions",
        "name_version",
        "patch_document",
        "patch_option",
        "point_at",
        "propose_option",
        "propose_story_option",
        "propose_url_option",
        "read_document",
        "remove_data",
        "reply_feedback",
        "restore_version",
        "wait_for_feedback",
        "write_design_css",
        "write_document",
    ]
    assert ok_text == "wrote option a of design home"
    assert bad_is_error
    assert "lowercase" in bad_text
    assert (tmp_path / "product" / "designs" / "home.yaml").exists()
