"""MCP server for the demo board: the agent's tools on the same files the page shows.

Run on stdio: ``deskc mcp``. The web server (``deskc serve``) watches the files, so
everything written here appears on every open page at once.

The agent proposes options and writes documents. It never chooses an option: that is the
person's decision, and ``choose`` is not a tool here.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from deskc import store
from deskc.log import LOG

INSTRUCTIONS = """\
A shared board of design options and documents. People watch it live in a browser.
- Propose design options as complete HTML pages (inline CSS, no external files). Give each
  option a short note that says what is different from the others.
- Write documents as markdown. Start with a '# Title' line.
- Read get_choices before you change a design: a person may have chosen or rejected options.
- Never ask to choose an option for the person. You cannot.
"""

_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)


@contextmanager
def refuse_bad_input() -> Generator[None]:
    """Turn a store error into a tool error, so the agent reads the reason."""
    try:
        yield
    except (ValueError, KeyError, FileNotFoundError) as exc:
        raise ToolError(str(exc) or exc.__class__.__name__) from exc


server = MCPServer("design-demo", version="0.0.0", instructions=INSTRUCTIONS)


@server.tool(annotations=_READ)
def list_artifacts() -> dict[str, Any]:
    """The designs (with their options) and the documents on the board."""
    LOG.info("agent listed the board")
    return {
        "designs": [asdict(d) for d in store.load_designs()],
        "documents": [asdict(d) for d in store.load_documents()],
    }


@server.tool(annotations=_READ)
def get_choices() -> list[dict[str, Any]]:
    """For each design: the option a person chose (or None) and the state of every option."""
    LOG.info("agent read the choices")
    return [
        {"design": d.slug, "chosen": d.chosen, "states": {o.id: o.state for o in d.options}}
        for d in store.load_designs()
    ]


@server.tool(annotations=_READ)
def read_document(slug: str) -> str:
    """The markdown of one document."""
    LOG.info("agent read document %s", slug)
    with refuse_bad_input():
        return store.read_document(slug)


@server.tool(annotations=_WRITE)
def write_document(slug: str, markdown: str, title: str | None = None) -> str:
    """Create or replace a document. Its place on the canvas is kept."""
    LOG.info("agent wrote document %s", slug)
    with refuse_bad_input():
        store.write_document(slug, markdown, title)
    return f"wrote document {slug}"


@server.tool(annotations=_WRITE)
def propose_option(  # noqa: PLR0913, PLR0917 (the tool's arguments)
    design: str,
    option_id: str,
    html: str,
    note: str,
    serves: list[str] | None = None,
    view: str | None = None,
    title: str | None = None,
) -> str:
    """Add or replace one design option as a full HTML page.

    Pass ``view`` (for example ``web:/sales/invoices``) and ``title`` to create a new design.
    """
    LOG.info("agent proposed option %s in design %s", option_id, design)
    with refuse_bad_input():
        store.propose_option(design, option_id, html, note, tuple(serves or ()), view, title)
    return f"wrote option {option_id} of design {design}"


def run() -> None:
    """Serve the tools on stdio."""
    server.run("stdio")
